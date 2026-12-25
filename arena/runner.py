from __future__ import annotations
import asyncio
from concurrent.futures import ThreadPoolExecutor
import functools
import time
import chess
import chess.syzygy
import psutil
from .models import go_command
from .openings import tournament_clocks
from .store import Store,SavingError
from .uci import UciEngine,EngineFailure
from .resources import usage,game_cost
from .search_history import SearchHistory,white_info
from .opening_history import Blocked as OpeningBlocked

class Database:
    """One database actor; fsync/PGN/backup never block the chess event loop."""
    def __init__(self):
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='DurableStore');self.store=None
        from .durable_batch import DurableBatch
        self.move_commits=DurableBatch(self,'move_batch',delay=.001)
        self.result_commits=DurableBatch(self,'finish_batch',limit=16)
        self.evidence_commits=DurableBatch(self,'evidence_batch')
        self.start_commits=DurableBatch(self,'starting_clocks_batch')
        self.backup_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='RecoveryBackup')
    async def open(self,folder,*,defer_maintenance=False,startup_progress=None,defer_periodic_check=None):
        open_store = functools.partial(Store, folder, defer_maintenance=defer_maintenance,
                                       startup_progress=startup_progress, defer_periodic_check=defer_periodic_check)
        self.store = await asyncio.get_running_loop().run_in_executor(self.executor, open_store)
        return self
    async def call(self,method,*args,**kwargs):
        loop=asyncio.get_running_loop()
        if method=='backup':return await loop.run_in_executor(self.backup_executor,functools.partial(self.store.backup,*args,**kwargs))
        if method=='retry_saving':
            # Verify the backup before clearing a previous saving failure.
            await self.call('backup');kwargs['backup']=False
        needs_backup=method in ('create_tournament','edit_tournament') and kwargs.get('backup',True)
        if method in ('create_tournament','edit_tournament'):kwargs['backup']=False
        result=await loop.run_in_executor(self.executor,functools.partial(getattr(self.store,method),*args,**kwargs))
        if needs_backup:await self.call('backup')
        return result
    async def close(self):
        # Drain cancelled/background backup requests before releasing writer.lock.
        await asyncio.gather(*(queue.drain() for queue in (
            self.move_commits,self.result_commits,self.evidence_commits,self.start_commits)))
        await asyncio.get_running_loop().run_in_executor(self.backup_executor,lambda:None)
        await self.call('close');self.executor.shutdown();self.backup_executor.shutdown()

    async def save_move(self,*args):
        await self.move_commits.save(*args)

    def metrics(self):
        return {'moves':self.move_commits.status(),'results':self.result_commits.status(),
                'evidence':self.evidence_commits.status(),'starts':self.start_commits.status()}

class Runner:
    def __init__(self,db):
        self.db=db;self.tasks={};self.live={};self.closed=False;self.error='';self.last_backup=time.monotonic();self.scheduler=None
        self.max_active=0;self.completed=0;self.started=time.monotonic();self.memory_budgets={};self.experiment_task=None;self.experiment_id=None;self.backup_task=None
        from collections import deque
        self.recent_finished=deque(maxlen=64)
        self.lifecycle_lock=asyncio.Lock();self.maintenance=False
        self.storage_task=None;self.backup_requested=False
        self.admission_scans={};self.resource_probes={}
        self.slot_free=asyncio.Event()
        from .engine_pool import MatchPool
        self.pool=MatchPool()
        self.worker_process=psutil.Process()
        from .space_reserve import Reserve
        self.reserve=Reserve()
        self.search_histories={};self.external_resources={}
        from .shared_scheduler import FairShare
        self.fair_share=FairShare();self.scheduling_status={}
        from .runtime_evidence import RunRecorder
        self.runtime=RunRecorder(db)
        from .pgn_output import Outputs
        self.pgn_outputs=Outputs(db)
        from .delay_watch import DelayWatch
        self.delay_watch=DelayWatch()
        self.cpu_readback=None;self.cpu_watch={};self.cpu_last=None;self.cpu_faults=0

    async def _check_masks(self):
        from .cpu_pool import inspect_masks
        while not self.closed:
            await asyncio.sleep(2)
            entries=[(aid,side,p,allowed) for (aid,side),(p,allowed) in self.cpu_watch.items()]
            checked=await asyncio.to_thread(inspect_masks,entries)
            self.cpu_last=dict(time=time.time(),checked=len(checked),expected=len(entries))
            for aid,side,actual,valid in checked:
                view=self.live.get(aid)
                if not view or view.get('status')=='Finishing' or valid or view.get('cpu_fault'):continue
                if (aid,side) not in self.cpu_watch:continue
                self.cpu_faults+=1
                view['cpu_fault']='CPU affinity exceeded for '+side+' in game '+str(view['number']+1)
                await self.db.call('audit',view['tid'],'cpu_affinity_violation',
                    {'attempt':aid,'side':side,'actual':actual,'assignment':view.get('cpu_assignment')})

    async def start(self):
        if getattr(self.db.store,'cpu_pool',None):
            self.cpu_readback=asyncio.create_task(self._check_masks())
        self.pgn_outputs.task=asyncio.create_task(self.pgn_outputs.loop())
        if self.db.store.startup_pending:
            self.maintenance=True
            self.storage_task=asyncio.create_task(self._finish_startup())
        self.scheduler=asyncio.create_task(self._schedule())

    def resource_usage(self,*,reserve_for_match=False):
        # Idle processes still occupy memory. The same two match profiles can
        # replace them one-for-one, every other consumer must reserve the cost.
        held=[] if reserve_for_match else self.pool.cost()
        return usage([*self.live.values(),*self.external_resources.values(),*held])

    async def _finish_startup(self):
        from .storage import progress
        async with self.lifecycle_lock:
            try:await self.db.call('finish_startup')
            except Exception as exc:
                self.error=str(exc)
                progress(self.db.store,busy=False,phase='Failed',error=str(exc))
            finally:self.maintenance=False

    def request_backup(self):
        # A committed setup is already durable in SQLite's WAL. A recovery copy
        # must not delay its acknowledgement or turn a successful save into an
        # apparent failure. Coalesce requests, including edits during a copy.
        self.backup_requested=True

    async def _schedule(self):
        while not self.closed:
            self.slot_free.clear()
            try:
                async with self.lifecycle_lock:
                    if self.maintenance:
                        await asyncio.sleep(.05)
                        continue
                    await self.db.call('export_pending')
                    await self.db.call('activity_call','observe',{v['tid'] for v in self.live.values()})
                    if self.backup_task and self.backup_task.done():
                        completed_backup=self.backup_task;self.backup_task=None;self.last_backup=time.monotonic()
                        completed_backup.result()
                    from .storage import backup_interval
                    if not self.backup_task and (self.backup_requested or time.monotonic()-self.last_backup>backup_interval(self.db.store.storage_settings,self.db.store.backup_state)):
                        self.backup_requested=False
                        self.backup_task=asyncio.create_task(self.db.call('backup',force=False))
                    if self.error or self.db.store.failure:
                        await self.pool.activate(None)
                        try:
                            await self.db.call('queue_call','hold','Worker or saving failure. Resolve the error before resuming the queue.')
                            await self.db.call('event_call','hold','Worker or saving failure. Resolve the error before resuming the event.')
                        except SavingError:pass
                        await asyncio.sleep(.25);continue
                    if await self.reserve.low(self.db.store):
                        await self.pool.activate(None)
                        active={v['tid'] for v in self.live.values()}
                        await self.db.call('pause_for_space',active,self.reserve.reading)
                        await self.runtime.update(active,active)
                        await asyncio.sleep(.2)
                        continue
                    await self.db.call('event_call','tick',{v['tid'] for v in self.live.values()},bool(self.experiment_task and not self.experiment_task.done()))
                    await self.db.call('queue_call','tick',{v['tid'] for v in self.live.values()},bool(self.experiment_task and not self.experiment_task.done()))
                    if self.experiment_task and not self.experiment_task.done():
                        await self.pool.activate(None)
                        await asyncio.sleep(.1);continue
                    if self.experiment_task and self.experiment_task.done():
                        if not self.experiment_task.cancelled() and self.experiment_task.exception():raise self.experiment_task.exception()
                        self.experiment_task=None;self.experiment_id=None
                    tournaments=await self.db.call('rows',"SELECT id,state FROM tournaments WHERE state IN ('running','draining') ORDER BY created")
                    await self.runtime.update({v['id'] for v in tournaments},{v['tid'] for v in self.live.values()})
                    event_schedule=await self.db.call('event_call','scheduling')
                    shared=(event_schedule['execution_mode']=='parallel') if event_schedule else self.db.store.queue_status.get('execution_mode')=='parallel'
                    if (shared or self.external_resources or len(tournaments)!=1 or
                        tournaments[0]['state']!='running' or tournaments[0]['id']!=self.pool.tid):
                        await self.pool.activate(None)
                    if shared:await self._schedule_shared(event_schedule)
                    for item in ([] if shared else tournaments):
                        tid=item['id'];t=await self.db.call('runtime_tournament',tid)
                        active=sum(v['tid']==tid for v in self.live.values())
                        if item['state']=='draining':
                            if not active:await self.db.call('set_state',tid,'paused')
                            continue
                        # Queued comparisons share one global budget; first running
                        # tournament completes before the next tournament dispatches.
                        if self.live and any(v['tid']!=tid for v in self.live.values()):break
                        budget=t['settings']['concurrency']
                        if tid not in self.memory_budgets:self.memory_budgets[tid]=int(psutil.virtual_memory().available/2**20*.85)
                        admission=t['settings']|{'memory_budget_mb':t['settings'].get('memory_budget_mb') or self.memory_budgets[tid]}
                        await self.runtime.begin(tid,t['settings'],admission)
                        pairing=await self.db.call('fill_queue',tid,max(4,budget*2),True)
                        if pairing:
                            from .rounds import build_plan
                            plan=await asyncio.to_thread(build_plan,pairing)
                            await self.db.call('apply_round_plan',plan)
                            await self.db.call('fill_queue',tid,max(4,budget*2),True)
                        simple_match=t['settings']['format']=='match' and t['slot_count']==2
                        if (simple_match and t['settings'].get('reuse_engines') and
                                len(tournaments)==1 and not self.external_resources):
                            await self.pool.activate(tid)
                        if simple_match and len(self.tasks)<budget:
                            used=self.resource_usage(reserve_for_match=self.pool.tid==tid)
                            batch,why=await self.db.call('dispatch_match',tid,used,admission,budget-len(self.tasks))
                            for g,wp,bp in batch:
                                self._launch(g,t,wp,bp)
                            if why and not batch and not self.tasks and not used['threads'] and not used['memory_mb'] and not used['gpu']:
                                await self.db.call('execute',"UPDATE tournaments SET state='paused',note=? WHERE id=?",('No remaining game fits the resource budgets: '+why+'. Adjust profile resources or tournament budgets.',tid))
                            if not batch and self.pool.idle:
                                await self.pool.clear()
                        # A swarm of very short games can free boards faster than
                        # the scheduler can fill them. Bound a turn even when the
                        # board limit is never reached. Pause, backup, PGN output
                        # and the disk-space reserve must all get another turn.
                        launches=0
                        pass_started=time.monotonic()
                        while not simple_match and len(self.tasks)<budget:
                            if launches>=32 or (launches and time.monotonic()-pass_started>=.10):
                                self.slot_free.set()
                                break
                            used=self.resource_usage()
                            if t['settings']['format']=='round_robin':
                                selected=await self.db.call('dispatch',tid,used,admission,self.admission_scans.get(tid),
                                                            reservations=min(32-launches,budget-len(self.tasks)))
                            else:
                                selected=await self.db.call('dispatch',tid,used,admission,self.admission_scans.get(tid))
                            self.admission_scans[tid]=selected['scan']
                            g=selected['game']
                            if not g:
                                # Games can finish while dispatch runs on the DB actor.
                                # A rejection using occupied resources is not evidence
                                # that the remaining games cannot fit an empty machine.
                                if not self.tasks and not used['threads'] and not used['memory_mb'] and not used['gpu'] and selected['exhausted'] and selected['reason']:
                                    await self.db.call('execute',"UPDATE tournaments SET state='paused',note=? WHERE id=?",('No remaining game fits the resource budgets: '+selected['reason']+'. Adjust profile resources or tournament budgets.',tid))
                                break
                            wp=selected['white'];bp=selected['black']
                            self._launch(g,t,wp,bp)
                            launches+=1
                            for extra,wp,bp in selected.get('additional',()):
                                self._launch(extra,t,wp,bp)
                                launches+=1
                        if t['settings']['format']=='sprt':
                            snap=await self.db.call('snapshot',tid,0,1,compact=True)
                            if snap.get('sprt',{}).get('decision') in ('H0','H1') and not snap['sprt_status']['can_diagnostic_start']:
                                await self.db.call('set_state',tid,'draining')
                        if not any(v['tid']==tid for v in self.live.values()):
                            t=await self.db.call('runtime_tournament',tid)
                            unfinished=await self.db.call('one',"SELECT count(*) n FROM games WHERE tid=? AND invalid=0 AND state IN ('running','pending')",(tid,))
                            if not unfinished['n'] and t['cursor']*(2 if t['settings']['paired'] else 1)>=t['schedule_total'] and t['settings']['format'] not in ('swiss','knockout','double_elimination','ladder'):
                                await self.db.call('execute',"UPDATE tournaments SET state='completed' WHERE id=?",(tid,))
                        if self.tasks:break
                    if not self.tasks and not tournaments and not self.external_resources:
                        experiment=await self.db.call('one',"SELECT id FROM experiments WHERE state='running' ORDER BY created LIMIT 1")
                        if experiment:
                            case=await self.db.call('experiment_claim',experiment['id'])
                            if case:
                                from .experiments import execute
                                self.experiment_id=experiment['id'];self.experiment_task=asyncio.create_task(execute(self.db,case))
            except asyncio.CancelledError:break
            except OpeningBlocked as exc:
                self.admission_scans.pop(exc.tid,None)
                try:
                    await self.db.call('queue_call','block',exc.tid,str(exc),exc.detail)
                except Exception as err:
                    self.error=str(err)
            except Exception as e:self.error=str(e)
            try:
                await asyncio.wait_for(self.slot_free.wait(),.1)
            except asyncio.TimeoutError:
                pass

    def _launch(self,g,t,wp,bp):
        self.live[g['aid']]={'tid':t['id'],'tournament_name':t['name'],'game':g['id'],'number':g['number'],
            'claim_draws':t['settings']['claim_draws'],'fen':g['opening']['fen'],'white':wp,'black':bp,'status':'Starting','ply':0,
            'ponder':t['settings']['ponder'],'resource_cost':game_cost(wp,bp,t['settings']['ponder'])}
        if g.get('cpu_assignment'):self.live[g['aid']]['cpu_assignment']=g['cpu_assignment']
        task=asyncio.create_task(self._game(g,t));self.tasks[g['aid']]=task
        task.add_done_callback(lambda task,aid=g['aid']:self._done(aid,task))
        self.max_active=max(self.max_active,len(self.tasks))

    async def _schedule_shared(self,event_schedule=None):
        from .shared_scheduler import EMPTY
        limits=(event_schedule['resources'] if event_schedule else self.db.store.queue_status['resources'])|{'gpu_default_limit':1}
        if not limits.get('cpu_budget'):return
        candidates=await self.db.call('queue_call','candidates')
        self.resource_probes={k:v for k,v in self.resource_probes.items() if k in {c['id'] for c in candidates}}
        active={}
        for view in self.live.values():active[view['tid']]=active.get(view['tid'],0)+1
        self.scheduling_status={k:v for k,v in self.scheduling_status.items() if k in {c['id'] for c in candidates}}
        eligible=[]
        for c in candidates:
            tid=c['id']
            if c['state']=='draining':
                if not active.get(tid):await self.db.call('set_state',tid,'paused')
                self.scheduling_status[tid]='Finishing active games';continue
            if c['dependency']:
                await self.db.call('queue_call','block',tid,c['dependency']);continue
            if active.get(tid,0)>=c['game_limit']:
                self.scheduling_status[tid]='Tournament game limit reached';continue
            eligible.append(c)
        self.fair_share.update(self.live.values(),candidates,limits)
        if self.fair_share.reservation not in {c['id'] for c in eligible}:self.fair_share.reservation=None
        started=time.monotonic();checked=set();cache={};launches=0
        # Bounded scheduler work per pass, independent of the saved queue size.
        while eligible and len(self.tasks)<limits['concurrency'] and launches<32 and time.monotonic()-started<.10:
            available=[c for c in eligible if c['id'] not in checked]
            if not available:break
            c=self.fair_share.order(available)[0];tid=c['id'];self.fair_share.attempted(tid);checked.add(tid)
            reserve=self.fair_share.reservation and self.fair_share.reservation!=tid
            if reserve and len(self.tasks)>=limits['concurrency']-1:
                self.scheduling_status[tid]='Reserving resources for the next game';continue
            if c['state']=='paused':
                await self.db.call('set_state',tid,'running');c['state']='running'
            t=cache.get(tid) or await self.db.call('runtime_tournament',tid);cache[tid]=t;s=t['settings']
            budget=s['concurrency']
            if tid not in self.memory_budgets:self.memory_budgets[tid]=int(psutil.virtual_memory().available/2**20*.85)
            local=s|{'memory_budget_mb':s.get('memory_budget_mb') or self.memory_budgets[tid]}
            pairing=await self.db.call('fill_queue',tid,max(4,min(budget,limits['concurrency'])*2),True)
            if pairing:
                from .rounds import build_plan
                plan=await asyncio.to_thread(build_plan,pairing);await self.db.call('apply_round_plan',plan)
                await self.db.call('fill_queue',tid,max(4,min(budget,limits['concurrency'])*2),True)
            used=self.resource_usage();local_used=usage(v for v in self.live.values() if v['tid']==tid)
            admission=limits|{'_local_used':local_used,'_local_limits':local}
            if reserve and self.fair_share.reservation_cost:admission['_reservation_cost']=self.fair_share.reservation_cost
            selected=await self.db.call('dispatch',tid,used,admission,self.admission_scans.get(tid))
            self.admission_scans[tid]=selected['scan'];g=selected['game']
            if g:
                self.resource_probes.pop(tid,None)
                await self.runtime.begin(tid,s,local,shared=limits,priority=c['priority'])
                self._launch(g,t,selected['white'],selected['black']);launches+=1
                self.fair_share.started(tid,self.live[g['aid']]['resource_cost'],limits,c['priority'])
                self.scheduling_status[tid]='Running';active[tid]=active.get(tid,0)+1
                if active[tid]<budget:checked.discard(tid)
            else:
                self.scheduling_status[tid]=selected['reason'] or 'Waiting for pairing or active games'
                if selected['reason'] and selected['exhausted']:
                    probe_limits=limits|{'_local_used':EMPTY,'_local_limits':local}
                    probe=await self.db.call('dispatch',tid,EMPTY,probe_limits,self.resource_probes.get(tid),256,True)
                    self.resource_probes[tid]=probe['scan']
                    if probe['game']:
                        self.fair_share.blocked(tid,game_cost(probe['white'],probe['black'],s['ponder']))
                        if self.fair_share.reservation==tid:
                            self.scheduling_status[tid]='Reserving resources for the next game'
                    elif probe['exhausted'] and probe['reason']:
                        await self.db.call('queue_call','block',tid,'No remaining game fits the resource budgets: '+probe['reason'])
                        if self.fair_share.reservation==tid:self.fair_share.reservation=None
                await self._settle_shared(tid,s)
        if len(self.tasks)>=limits['concurrency']:
            for c in eligible:
                if not active.get(c['id']):self.scheduling_status[c['id']]='Shared game limit reached'

    async def _settle_shared(self,tid,settings):
        if settings['format']=='sprt':
            decision=await self.db.call('one',"SELECT json_extract(body,'$.frozen') frozen FROM sequential_state WHERE tid=?",(tid,))
            if decision and decision['frozen']:
                pending=await self.db.call('one',"SELECT 1 FROM games WHERE tid=? AND invalid=0 AND mode='diagnostic' AND state='pending' LIMIT 1",(tid,))
                if not pending:await self.db.call('set_state',tid,'draining')
        if not any(v['tid']==tid for v in self.live.values()):
            t=await self.db.call('runtime_tournament',tid)
            unfinished=await self.db.call('one',"SELECT 1 FROM games WHERE tid=? AND invalid=0 AND state IN ('running','pending') LIMIT 1",(tid,))
            if not unfinished and t['cursor']*(2 if settings['paired'] else 1)>=t['schedule_total'] and settings['format'] not in ('swiss','knockout','double_elimination','ladder'):
                await self.db.call('execute',"UPDATE tournaments SET state='completed' WHERE id=?",(tid,))

    def _done(self,aid,task):
        self.tasks.pop(aid,None);self.live.pop(aid,None)
        self.slot_free.set()
        self.search_histories.pop(aid,None)
        if not task.cancelled() and task.exception():self.error=str(task.exception())

    async def _game(self,g,t):
        try:
            await self._assigned_game(g,t)
        finally:
            for side in ('white','black'):self.cpu_watch.pop((g['aid'],side),None)
            if 'cpu_assignment' in g:await self.db.call('release_cpus',g['aid'])

    async def _assigned_game(self,g,t):
        lease={'engines':{},'keep':False,'closed':False}
        try:
            await self._play_game(g,t,lease)
        finally:
            engines=lease['engines']
            if lease['keep'] and self.pool.enabled(g,t) and not self.closed and not self.error:
                self.pool.put(g,engines,self.live[g['aid']]['resource_cost'])
            elif not lease['closed'] and engines:
                from .engine_pool import close_engines
                await close_engines(engines.values())

    async def _play_game(self,g,t,lease):
        aid=g['aid'];s=t['settings']
        participants=self.live.get(aid,{})
        white=participants.get('white') or await self.db.call('participant',g['tid'],g['white'])
        black=participants.get('black') or await self.db.call('participant',g['tid'],g['black'])
        from .knockout import game_label
        profiles={chess.WHITE:white,chess.BLACK:black};engines=lease['engines'];clocks=tournament_clocks(s,g['opening'],white,black)
        board=chess.Board(g['opening']['fen'],chess960=s['chess960']);result='*';reason='interrupted';detail='';identity={};tablebase=None;turn=board.turn;save_failed=False;referee_notes=set()
        elapsed_by_side={}
        failed_search=None
        observed_searches=[]
        current_fen=board.fen()
        root_command=board.fen(shredder=True) if board.chess960 else current_fen
        protocol_history=[]
        from .crown_marks import opening_marks
        crown_marks=opening_marks(g['opening'],s['chess960'])
        recorders=[]
        def clock_snapshot():return {side:clocks[color].snapshot()|{'elapsed':elapsed_by_side.get(side,0)} for side,color in [('white',chess.WHITE),('black',chess.BLACK)]}
        view=self.live.get(aid,{})
        view.update(clocks=clock_snapshot(),clock_active=None,last_move_seconds=elapsed_by_side,searches={},competition_label=game_label(s,g['round'],g['opening']),crown_squares=crown_marks.snapshot(),knight_facings=crown_marks.knight_snapshot(),captured=crown_marks.capture_snapshot())
        self.search_histories[aid]={}
        try:
            if not g.get('starting_clocks_saved'):
                await self.db.start_commits.save(aid,view['clocks'])
            engines.update(await self.pool.take(g,t,profiles))
            for color in (chess.WHITE,chess.BLACK):
                from .runtime_evidence import EngineRecorder
                turn=color
                e=engines.get(color)
                if e is not None:
                    from .engine_pool import reset
                    try:
                        await reset(e,s)
                        self.pool.reused+=1
                    except EngineFailure as exc:
                        if exc.reason=='configuration_changed':
                            raise
                        # A stale resident process does not lose a new game.
                        # Fall back to the same fresh-start path as a new match.
                        self.pool.fallbacks+=1
                        await e.close()
                        e=None
                fresh=e is None
                if fresh:
                    e=UciEngine(profiles[color],s)
                    if 'cpu_assignment' in g:
                        e.placement=g['cpu_assignment'].get('white' if color else 'black') or {}
                    engines[color]=e
                    self.pool.fresh+=1
                    if s.get('reuse_engines'):
                        e.runtime.update(process_policy='clear_hash',process_reused=False)
                recorder=EngineRecorder(self.db,aid,'white' if color else 'black',e,self.runtime.sessions.get(g['tid'],{}).get('id'));recorders.append(recorder);e.runtime_hook=recorder.changed
                if fresh:
                    await e.start()
                else:
                    recorder.changed()
                seat='white' if color else 'black'
                if g.get('cpu_assignment') and e.process:
                    try:self.cpu_watch[aid,seat]=(psutil.Process(e.process.pid),tuple(g['cpu_assignment'][seat]['cpus']))
                    except psutil.Error:pass
                identity['white' if color else 'black']=dict(e.identity)
                # All searches in this game share the same root, including
                # pondering. The full move list still travels with every command.
                e.game_origin=root_command
                e.game_board=board
                e.game_history=protocol_history
                def telemetry(info,color=color,engine=e):
                    view=self.live.get(aid)
                    if view and view.get('status')==('White thinking' if color else 'Black thinking') and engine.info_position==view.get('fen'):
                        data=white_info(info,color)
                        from .search_history import intention
                        pv=data.get('pv')
                        candidate=(pv or '').partition(' ')[0]
                        previous=(view.get('info') or {}).get('intention')
                        if previous and previous['fen']==view['fen'] and previous['uci']==candidate:
                            data['intention']=previous
                        else:
                            data['intention']=intention(board,pv,fen=view['fen'])
                        side='white' if color else 'black'
                        history=self.search_histories[aid][side];history.record(white_info(engine.last_update,color))
                        view['info']=data;view['info_side']=side
                        view['searches']={**view['searches'],side:{**view['searches'][side],'info':data,'history_revision':history.revision}}
                e.info_hook=telemetry
            if s.get('syzygy_path'):tablebase=chess.syzygy.open_tablebase(s['syzygy_path'])
            streak=[];book_exited=set()
            while True:
                turn=board.turn
                outcome=board.outcome(claim_draw=False)
                if outcome:result=outcome.result();reason=outcome.termination.name.lower();break
                if s['claim_draws'] and (board.is_fifty_moves() or board.is_repetition(3)):
                    result='1/2-1/2';reason='fifty_moves' if board.is_fifty_moves() else 'threefold_repetition';break
                if s['max_plies'] and len(board.move_stack)>=s['max_plies']:result='1/2-1/2';reason='max_plies_adjudication';break
                if tablebase and len(board.piece_map())<=7 and not board.castling_rights:
                    from .referee import syzygy_decision
                    decision=await asyncio.to_thread(syzygy_decision,tablebase,board)
                    if decision['result']:result=decision['result'];reason=decision['reason'];detail=decision['note'];break
                    self.live.get(aid,{})['tablebase_note']=decision['note']
                    if decision['note'] and decision['note'] not in referee_notes:
                        referee_notes.add(decision['note']);await self.db.call('log',aid,['# Referee: '+decision['note']])
                cmd=go_command(clocks[turn],clocks[chess.WHITE],clocks[chess.BLACK])
                view=self.live.get(aid,{})
                side='white' if turn else 'black'
                book=profiles[turn].get('move_book') if s.get('use_engine_books',True) else None
                book_move=None
                # Stop using this profile's book on its first miss. Re-entry is
                # deliberately disabled, making the handoff to search explicit.
                if book and side not in book_exited:
                    absolute_ply=board.ply()
                    if book['max_plies'] and absolute_ply>=book['max_plies']:book_exited.add(side)
                    else:
                        from .move_books import key,choose
                        rows=await self.db.call('book_candidates',book['id'],key(board))
                        book_move=choose(board,rows,book,(s['seed'],g['number'],g['white'] if turn else g['black'],book['id'],key(board),absolute_ply))
                        if book_move is None:book_exited.add(side)
                search={'ply':len(board.move_stack)+1,'move_number':board.fullmove_number,'info':{},'complete':False,'history_revision':0}
                history=SearchHistory();self.search_histories[aid][side]=history
                view.update(status='White thinking' if turn else 'Black thinking',clock_active=side,fen=current_fen,search_started=time.monotonic(),command=cmd,info={},info_side=side,searches={**view['searches'],side:search})
                # Preserve clock debt: tolerance is a bound on the overrun, not
                # a fresh allowance for every move after the clock reaches zero.
                if book_move:
                    view.update(status='Playing book move',clock_active=None)
                    view.pop('search_started',None)
                    if engines[turn].pondering:await engines[turn].stop_ponder()
                    engines[turn].ponder_candidate=None
                    move,elapsed,info=book_move,0,{'source':'book','book_id':book['id'],'book_name':book['name'],'book_policy':book['policy']}
                else:
                    engines[turn].next_search_fen=current_fen
                    move,elapsed,info=await engines[turn].play(board,cmd,None if clocks[turn].budget is None else clocks[turn].budget-s['overhead'])
                    sent=engines[turn].search_started
                    if sent is not None:
                        observed_searches.append((sent,sent+elapsed,search['ply'],side,False))
                if view.get('cpu_fault'):raise EngineFailure('configuration_changed',view['cpu_fault'])
                history.finish(board.uci(move),info)
                view['searches']={**view['searches'],side:{**search,'info':info,'complete':True,'elapsed':elapsed,'history_revision':history.revision}}
                clocks[turn].consume(elapsed,0 if book_move else s['overhead'])
                crown_marks.advance(board,move)
                san=board.san_and_push(move)
                protocol_history.append(board.peek().uci())
                view['last_move_seconds']['white' if turn else 'black']=elapsed
                view.pop('search_started',None)
                view.update(clock_active=None,status='Saving move',clocks=clock_snapshot())
                lines=list(engines[turn].log);engines[turn].log.clear()
                current_fen=board.fen()
                await self.db.save_move(aid,len(board.move_stack),move.uci(),san,current_fen,elapsed,view['clocks'],info,lines)
                view.update(fen=current_fen,ply=len(board.move_stack),last_move=move.uci(),san=san,info=info,crown_squares=crown_marks.snapshot(),knight_facings=crown_marks.knight_snapshot(),captured=crown_marks.capture_snapshot())
                if s['ponder'] and not book_move:await engines[turn].begin_ponder(board,go_command(clocks[turn],clocks[chess.WHITE],clocks[chess.BLACK]))
                streak.append(info.get('cp'));streak=streak[-max(s['resign_plies'],s['draw_plies']):]
                if s['resign_cp'] and len(streak)>=s['resign_plies']:
                    tail=streak[-s['resign_plies']:]
                    if all(v is not None and v>=s['resign_cp'] for v in tail):result='1-0';reason='resign_adjudication';break
                    if all(v is not None and v<=-s['resign_cp'] for v in tail):result='0-1';reason='resign_adjudication';break
                if s['draw_cp'] and len(board.move_stack)>=s['draw_after'] and len(streak)>=s['draw_plies'] and all(v is not None and abs(v)<=s['draw_cp'] for v in streak[-s['draw_plies']:]):
                    result='1/2-1/2';reason='draw_adjudication';break
        except EngineFailure as e:
            if view.get('cpu_fault'):e=EngineFailure('configuration_changed',view['cpu_fault'])
            failed_search=e.timing
            if e.reason=='configuration_changed':
                result='*';reason='interrupted';detail=str(e)
                await self.db.call('execute',"UPDATE tournaments SET state='draining',note=? WHERE id=?",(detail+(' Review CPU allocation before resuming.' if detail.startswith('CPU ') else ' Restore the recorded file before resuming.'),g['tid']))
            else:result='0-1' if turn else '1-0';reason=e.reason;detail=str(e)
        except asyncio.CancelledError:result='*';reason='interrupted';detail='User cancelled active game; requeued from opening'
        except SavingError as e:save_failed=True;self.error=str(e)
        except Exception as e:result='*';reason='interrupted';detail='Worker error: '+str(e);self.error=detail
        finally:
            # Stop display timing before process shutdown or disk I/O. A failed
            # search spends time but earns no increment or stage bonus.
            started=view.pop('search_started',None)
            if started is not None:
                engine=engines.get(turn)
                clock=clocks[turn]
                if failed_search is not None:
                    # The referee has already measured the reply or watchdog.
                    # Never add event-loop latency to the final clock display.
                    elapsed=failed_search['elapsed']
                    if engine and engine.search_started is not None and failed_search['kind']!='before_search':
                        sent=engine.search_started
                        observed_searches.append((sent,sent+min(elapsed,failed_search['allowance']),
                                                  len(board.move_stack)+1,'white' if turn else 'black',True))
                    failed_search.update(clock_before=clock.remaining if clock.tc.clocked else None,
                                         budget=clock.budget,overhead=s['overhead'] if clock.budget is not None else None,
                                         tolerance=s['tolerance'] if reason=='timeout' else None)
                else:
                    elapsed=max(0,time.perf_counter()-engine.search_started) if engine and engine.search_started is not None else max(0,time.monotonic()-started)
                view['last_move_seconds']['white' if turn else 'black']=elapsed
                if clock.tc.clocked:
                    delay=clock.tc.delay if clock.tc.kind in ('delay','bronstein') else 0
                    clock.remaining=max(0,clock.remaining-max(0,elapsed+s['overhead']-delay))
            view.update(clock_active=None,status='Finishing',clocks=clock_snapshot())
            if failed_search is not None:
                view['clocks']['white' if turn else 'black']['search_failure']=failed_search
            keep=not save_failed and self.pool.reusable(g,t,engines,result,reason)
            if not keep:
                await asyncio.gather(*(e.close() for e in engines.values()),return_exceptions=True)
                lease['closed']=True
                if failed_search and turn in engines:
                    from .clock_audit import shutdown_evidence
                    shutdown_evidence(failed_search,engines[turn])
            if tablebase:tablebase.close()
            captured=await asyncio.gather(*(recorder.close() for recorder in recorders),return_exceptions=True)
            # Bound the lifetime of per-game references and process handles.
            for engine in engines.values():
                engine.info_hook=None
                engine.runtime_hook=None
                engine.game_origin=None
                engine.game_board=None
                engine.game_history=None
                engine.next_search_fen=None
            for error in captured:
                if isinstance(error,BaseException):save_failed=True;self.error='Saving engine runtime evidence failed: '+str(error)
            if not save_failed:
                review=self.delay_watch.review(observed_searches,reason in ('timeout','hang'))
                committed=await self.db.result_commits.save(aid,result,reason,detail,identity,view['clocks'],
                                                          [list(e.log) for e in engines.values()],review)
                self.completed+=1
                if committed and committed['ended'] is not None:
                    lease['keep']=keep and committed['reason']==reason
                    keys=('tid','game','number','fen','last_move','san','ply','clocks','crown_squares','knight_facings','captured','competition_label','claim_draws')
                    final={k:view[k] for k in keys if k in view}
                    final.update(attempt=aid,white={k:profiles[chess.WHITE].get(k) for k in ('id','name')},black={k:profiles[chess.BLACK].get(k) for k in ('id','name')},result=committed['result'],reason=committed['reason'],detail=committed['detail'],ended=committed['ended'],official=committed['official']==aid,clock_active=None,searches={},status=committed['result']+' · '+committed['reason'].replace('_',' '))
                    self.recent_finished.append(final)

    async def pause(self,tid,cancel=False):
        await self.db.call('set_state',tid,'draining')
        if self.pool.tid==tid:
            await self.pool.activate(None)
        if cancel:
            tasks=[self.tasks[aid] for aid,v in self.live.items() if v['tid']==tid]
            for task in tasks:task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            await self.db.call('set_state',tid,'paused')

    async def adjudicate(self,tid,gid,aid,result,note):
        # Complete the durable command and process cleanup even if the caller
        # closes its window or disconnects while waiting for the HTTP response.
        return await asyncio.shield(self._adjudicate(tid,gid,aid,result,note))

    async def _adjudicate(self,tid,gid,aid,result,note):
        async with self.lifecycle_lock:
            if not isinstance(aid,str):raise ValueError('Select a running game attempt')
            view=self.live.get(aid);task=self.tasks.get(aid)
            if not view or view['tid']!=tid or view['game']!=gid or not task or task.done() or not view.get('clocks') or view.get('status')=='Finishing':
                raise ValueError('This attempt is starting or already finishing. Refresh the game before adjudicating.')
            await self.db.call('request_adjudication',tid,gid,aid,result,note)
            # finish() reads the committed decision, including after a crash.
            # Never cancel a task already in cleanup: let it commit normally.
            if not task.done() and view.get('status')!='Finishing':task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            attempt=await self.db.call('one','SELECT result,reason,ended FROM attempts WHERE id=?',(aid,))
            if not attempt['ended'] or attempt['reason']!='manual_adjudication':
                raise SavingError(self.error or self.db.store.failure or 'Adjudication is saved but result finalization needs recovery. Stop and retry saving.')
            return {'ok':True,'attempt':aid,'result':attempt['result'],'reason':attempt['reason']}

    async def set_concurrency(self,tid,value,cpu_budget=None):
        # Serialize against dispatch: acknowledgement means no further games
        # can start using the previous limit. Existing tasks finish normally.
        async with self.lifecycle_lock:
            if self.maintenance:raise ValueError('Storage maintenance is in progress')
            if self.db.store.failure:raise SavingError(self.db.store.failure)
            result=await self.db.call('set_concurrency',tid,value,*(() if cpu_budget is None else (cpu_budget,)))
            if self.pool.tid==tid:
                await self.pool.activate(None)
            self.slot_free.set()
            return result|{'active':sum(v['tid']==tid for v in self.live.values())}

    def search_detail(self,aid,side):
        if side not in ('white','black'):raise ValueError('Select White or Black')
        view=self.live.get(aid);history=self.search_histories.get(aid,{}).get(side)
        if not view or not history:return {'available':False}
        search=view['searches'][side]
        return history.snapshot()|{'available':True,'attempt':aid,'game':view['game'],'side':side,
          'ply':search['ply'],'move_number':search['move_number'],'complete':search['complete']}

    def status(self,*,compact=False):
        memory=psutil.virtual_memory()
        # Even cpu_percent(interval=None) can spend tens of milliseconds inside
        # Windows performance counters. Status polling shares the UCI event loop;
        # use the existing off-thread hardware sample instead of blocking replies.
        hardware=self.runtime.monitor.snapshot() if self.runtime.monitor else {}
        cpu=None if hardware.get('stale',True) else hardware.get('metrics',{}).get('cpu_percent')
        views=[]
        for aid,v in self.live.items():
            item=dict(v);item['attempt']=aid;item['search_elapsed']=max(0,time.monotonic()-v['search_started']) if 'search_started' in v else 0
            if compact:
                # Profile discovery can include hundreds of option definitions
                # and local file paths. A board needs a name and a stable ID.
                for side in ('white','black'):
                    item[side]={k:v[side].get(k) for k in ('name','id','threads','hash','gpu_group') if k in v.get(side,{})}
            views.append(item)
        try:worker_rss=self.worker_process.memory_info().rss
        except (OSError,psutil.Error):worker_rss=None
        return {'live':views,'recent_finished':list(self.recent_finished),'scheduling':{'used':self.resource_usage(),'waiting':dict(self.scheduling_status)},'player_active':bool(self.external_resources),'maintenance':self.maintenance,'error':self.error or self.db.store.failure,'cpu_percent':cpu,
          'memory_used_gb':round(memory.used/2**30,2),'memory_available_gb':round(memory.available/2**30,2),'logical_cpus':psutil.cpu_count(),
          'active_games':len(self.tasks),'max_active_games':self.max_active,'engine_process_bound':2*(len(self.tasks)+len(self.pool.idle)),
          'processes':self.pool.status(),
          'worker_rss_bytes':worker_rss,
          'space_reserve':self.reserve.reading,
          'snapshot_current':getattr(self.db.store,'backup_revision',-1)>=getattr(self.db.store,'data_revision',0),
          'games_finished':self.completed,'uptime':time.monotonic()-self.started,'pgn_outputs':list(self.pgn_outputs.status.values()),
          'durability':self.db.metrics() if hasattr(self.db,'metrics') else {},
          'backup':dict(self.db.store.backup_state)|{'retention':self.db.store.storage_settings['backup_copies'],'minimum_minutes':self.db.store.storage_settings['backup_minutes']}}

    async def delete_tournament(self,tid,name,keep_ratings=True):
        async with self.lifecycle_lock:
            if self.tasks or (self.experiment_task and not self.experiment_task.done()):
                raise ValueError('Stop or pause and drain all tournaments and experiments before deleting a tournament')
            self.maintenance=True
            try:
                await self.pgn_outputs.flush()
                if self.backup_task:
                    await self.backup_task;self.backup_task=None
                result=await self.db.call('delete_tournament',tid,name,keep_ratings)
                self.memory_budgets.pop(tid,None)
                self.admission_scans.pop(tid,None)
                return result
            finally:self.maintenance=False

    async def delete_events(self,ids,expected,keep_ratings=True):
        async with self.lifecycle_lock:
            if self.tasks or (self.experiment_task and not self.experiment_task.done()):
                raise ValueError('Stop or pause and drain all tournaments and experiments before deleting records.')
            self.maintenance=True
            try:
                await self.pgn_outputs.flush()
                if self.backup_task:
                    await self.backup_task;self.backup_task=None
                result=await self.db.call('event_call','delete_events',ids,expected,keep_ratings)
                for row in result['stages']:
                    self.memory_budgets.pop(row['tid'],None);self.admission_scans.pop(row['tid'],None)
                return result
            finally:self.maintenance=False

    async def optimize_storage(self):
        async with self.lifecycle_lock:
            if self.tasks or (self.experiment_task and not self.experiment_task.done()):
                raise ValueError('Stop or pause and drain all tournaments and experiments before storage maintenance')
            from .storage import ensure_idle
            await asyncio.get_running_loop().run_in_executor(self.db.executor,ensure_idle,self.db.store)
            self.maintenance=True
            try:
                if self.backup_task:
                    await self.backup_task;self.backup_task=None
                result=await self.db.call('optimize_storage')
                if self.error.startswith(('Storage cleanup did not finish:','Tournament deletion cleanup failed:','Backup saving failed:')):self.error=''
                self.last_backup=time.monotonic()
                return result
            finally:self.maintenance=False

    async def close(self):
        self.closed=True
        if self.cpu_readback:
            self.cpu_readback.cancel()
            await asyncio.gather(self.cpu_readback,return_exceptions=True)
        if self.storage_task:await asyncio.gather(self.storage_task,return_exceptions=True)
        if self.scheduler:self.scheduler.cancel();await asyncio.gather(self.scheduler,return_exceptions=True)
        if self.experiment_task:
            self.experiment_task.cancel();await asyncio.gather(self.experiment_task,return_exceptions=True)
        for task in list(self.tasks.values()):task.cancel()
        await asyncio.gather(*list(self.tasks.values()),return_exceptions=True)
        self.delay_watch.close()
        await self.pool.activate(None)
        try:
            await self.runtime.close()
            await self.db.call('activity_call','close')
            if self.backup_task:await asyncio.gather(self.backup_task,return_exceptions=True)
            await self.db.call('backup',force=False)
        finally:
            await self.pgn_outputs.close()
            if getattr(self.db.store,'cpu_pool',None):await asyncio.to_thread(self.db.store.cpu_pool.release)
            await self.db.close()
