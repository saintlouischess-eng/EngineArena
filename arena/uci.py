from __future__ import annotations
import asyncio
from .diagnostic_log import DiagnosticLog
import hashlib
import os
from pathlib import Path
import re
import shlex
import subprocess
import time
import chess
import chess.engine
from .windows_job import Job

class EngineFailure(Exception):
    def __init__(self,reason,detail,*,timing=None):
        super().__init__(detail)
        self.reason=reason
        self.timing=timing


async def search_result(future, started, allowance):
    """Event-loop timers may wake early on Windows. Only QPC decides expiry.

    wait() leaves the bestmove future intact while we re-arm an early timer.
    A reply carries its own read timestamp, checked by play() below.
    """
    deadline=started+allowance
    while not future.done():
        receipt=getattr(future,'receipt',None)
        if receipt is not None and receipt.snapshot() is not None:
            # The independent pipe reader has the reply. Let the protocol task
            # consume its queued info/bestmove; play() checks the receipt time,
            # never the delayed event-loop wakeup or the engine's own time field.
            return await asyncio.shield(future)
        remaining=deadline-time.perf_counter()
        if remaining<=0:raise asyncio.TimeoutError
        await asyncio.wait((future,),timeout=max(.001,remaining))
    return future.result()

def normalize_promotion(move):
    # Some engines (including Naum 4.6) use uppercase promotion pieces.
    # Accept that spelling only; the board must still validate the move.
    if len(move)==5 and move[4] in 'QRBN' and re.fullmatch(r'[a-h][1-8][a-h][1-8][QRBN]',move):return move[:4]+move[4].lower()
    return move


def parse_option(line):
    match=re.fullmatch(r'option name (.*?) type (check|spin|combo|button|string)(.*)',line)
    if not match:raise ValueError('Malformed UCI option: '+line)
    name,kind,tail=match.groups();values={};variants=[]
    for m in re.finditer(r' (default|min|max|var) (.*?)(?= (?:default|min|max|var) |$)',tail):
        key,value=m.groups()
        if key=='var':variants.append(value)
        else:values[key]=value
    default=values.get('default')
    if default=='<empty>':default=''
    option=chess.engine.Option(name,kind,default,int(values['min']) if 'min' in values else None,int(values['max']) if 'max' in values else None,variants)
    if default is not None:default=option.parse(default)
    return {'name':name,'type':kind,'default':default,'min':option.min,'max':option.max,'var':variants}

def validated_options(options,advertised):
    values={};lookup={k.lower():v for k,v in advertised.items()}
    for key,value in options.items():
        if key.lower() not in lookup:raise ValueError('Engine does not advertise option '+key)
        o=lookup[key.lower()];opt=chess.engine.Option(o['name'],o['type'],o['default'],o['min'],o['max'],o['var'])
        parsed=opt.parse(value)
        if o['name'] in values and values[o['name']]!=parsed:raise ValueError('Conflicting values for option '+o['name'])
        values[o['name']]=parsed
    return values

class UciEngine:
    workspace_pool=None
    def __init__(self,profile,settings):
        self.profile=profile;self.settings=settings;self.process=None;self.tasks=[];self.identity={};self.options={}
        self.log=DiagnosticLog();self.last_info={};self.search=None;self.uciok=None;self.ready=None;self.job=Job();self.error=None
        self.pondering=False;self.ponder_position=None;self.ponder_candidate=None;self.info_hook=None;self.last_update={};self.info_position=None
        self.runtime={};self.runtime_hook=None;self.process_started=None;self.process_ended=None;self.search_started=None
        self.info_received=None
        self.game_origin=None
        self.game_board=None
        self.game_history=None
        self.next_search_fen=None
        self.placement=None
        self.aux_cpu=None

    def runtime_changed(self,line=None):
        from .runtime_evidence import observe_line
        if line is not None and not observe_line(self.runtime,line):return
        if self.runtime_hook:self.runtime_hook()

    async def start(self):
        try:
            from .fingerprints import verify
            try:await asyncio.to_thread(verify,self.profile)
            except (ValueError,OSError) as e:raise EngineFailure('configuration_changed',str(e)) from e
            args=self.profile.get('args',[])
            if isinstance(args,str):args=shlex.split(args,posix=os.name!='nt');args=[a.strip('"') for a in args]
            from .engine_process import EngineProcess
            if self.placement is None and self.workspace_pool is not None:
                import uuid
                self.aux_cpu=uuid.uuid4().hex
                try:
                    self.placement=await asyncio.to_thread(self.workspace_pool.auxiliary,self.aux_cpu,self.profile)
                except Exception as err:
                    raise EngineFailure('configuration_changed','No CPU assignment for single engine: '+str(err)) from err
            placement=self.placement
            if os.name=='nt' and not placement and self.profile.get('affinity'):
                placement={'cpus':self.profile['affinity']}
            try:
                if placement:
                    self.job.close()
                    self.job=Job(placement['cpus'])
                self.process=await EngineProcess.create(self.profile['path'],*args,cwd=self.profile.get('cwd') or str(Path(self.profile['path']).parent),
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,placement=placement,job=self.job)
                if not placement:self.job.assign(self.process.pid)
            except (OSError,ValueError) as e:
                if placement:
                    raise EngineFailure('configuration_changed','CPU placement failed before play: '+str(e)) from e
                raise
            self.process_started=time.time();self.runtime_changed()
            if self.profile.get('affinity') and not placement:
                import psutil
                psutil.Process(self.process.pid).cpu_affinity(self.profile['affinity'])
            loop=asyncio.get_running_loop();self.uciok=loop.create_future()
            self.tasks=[asyncio.create_task(self._read()),asyncio.create_task(self._stderr())]
            await self.send('uci')
            try:await asyncio.wait_for(self.uciok,self.settings['startup_timeout'])
            except asyncio.TimeoutError:raise EngineFailure('startup_timeout','No uciok before startup watchdog')
            chosen=dict(self.profile.get('options',{}))
            for name,value in (('Threads',self.profile.get('threads',1)),('Hash',self.profile.get('hash',1024)),('Ponder',self.settings.get('ponder',False)),('UCI_Chess960',self.settings.get('chess960',False))):
                from .engine_options import find_name
                actual=find_name(self.options,name)
                supplied=find_name(chosen,name)
                if actual and (supplied is None or name in ('Ponder','UCI_Chess960')):
                    if supplied is not None:chosen.pop(supplied)
                    chosen[actual]=value
            if self.settings.get('chess960') and 'uci_chess960' not in {k.lower() for k in self.options}:raise EngineFailure('protocol_error','Engine does not advertise UCI_Chess960')
            try:options=validated_options(chosen,self.options)
            except ValueError as e:raise EngineFailure('protocol_error',str(e))
            self.runtime.update(options=options,advertised=list(self.options),affinity=list(placement['cpus']) if placement else self.profile.get('affinity',[]))
            if placement:self.runtime.update(cpu_gate='before_start',ordinary_pages=bool(placement.get('ordinary_pages')))
            self.runtime_changed()
            for k,v in options.items():
                await self.send('setoption name '+k+(' value '+str(v).lower() if isinstance(v,bool) else ' value '+str(v) if v is not None else ''))
            await self.send('ucinewgame');await self.ping()
        except (OSError,ValueError) as e:raise EngineFailure('crash','Engine launch/configuration failed: '+str(e)) from e

    async def ping(self):
        self.ready=asyncio.get_running_loop().create_future();await self.send('isready')
        try:await asyncio.wait_for(self.ready,self.settings['readiness_timeout'])
        except asyncio.TimeoutError:raise EngineFailure('readiness_timeout','No readyok before readiness watchdog')

    async def send(self,line):
        if '\n' in line or '\r' in line:raise EngineFailure('protocol_error','Newline in UCI command')
        self.log.append('> '+line)
        if not self.process or self.process.returncode is not None:raise EngineFailure('crash','Engine process exited')
        try:self.process.stdin.write((line+'\n').encode());return await self.process.stdin.drain()
        except (OSError,ConnectionError) as e:raise EngineFailure('crash',str(e)) from e

    async def _read(self):
        try:
            count=0
            while raw:=await self.process.stdout.readline():
                received=getattr(raw,'received',None)
                if received is None:received=time.perf_counter()
                count+=1
                lost=getattr(self.process.stdout,'discarded_info',0)
                if lost:self.log.overflow(lost)
                line=raw.decode('utf-8','replace').strip();self.log.append('< '+line)
                if line.startswith('info string '):self.runtime_changed(line)
                if line.startswith('id '):
                    key,_,value=line[3:].partition(' ');self.identity[key]=value
                elif line.startswith('option '):
                    o=parse_option(line);self.options[o['name']]=o
                elif line=='uciok' and self.uciok and not self.uciok.done():self.uciok.set_result(True)
                elif line=='readyok' and self.ready and not self.ready.done():self.ready.set_result(True)
                elif line.startswith('bestmove ') and self.search and not self.search.done():
                    if hasattr(raw,'receipt') and raw.receipt is not getattr(self.search,'receipt',None):continue
                    tokens=line.split();ponder=tokens[3] if len(tokens)>=4 and tokens[2]=='ponder' else None
                    self.search.set_result((tokens[1],received,ponder))
                elif line.startswith('info '):self._info(line,received)
                # Complete/timestamp a received reply before yielding for UI and
                # other engines. That fairness work must not extend its clock.
                if count%64==0:await asyncio.sleep(0)
            raise EngineFailure('crash',f'Engine stdout closed (exit {self.process.returncode})')
        except asyncio.CancelledError:pass
        except Exception as e:
            self.error=e if isinstance(e,EngineFailure) else EngineFailure('protocol_error',str(e))
            for f in (self.search,self.uciok,self.ready):
                if f and not f.done():f.set_exception(self.error)

    async def _stderr(self):
        try:
            count=0
            while raw:=await self.process.stderr.readline():
                lost=getattr(self.process.stderr,'discarded_info',0)
                if lost:self.log.overflow(lost,stderr=True)
                line='stderr '+raw.decode('utf-8','replace').strip();self.log.append(line);self.runtime_changed(line);count+=1
                if count%64==0:await asyncio.sleep(0)
        except asyncio.CancelledError:pass
        except (OSError,ValueError) as exc:self.log.append('# stderr capture stopped: '+str(exc))

    def _info(self,line,received=None):
        self.info_received=received if received is not None else time.perf_counter()
        native_started=getattr(getattr(self.process,'stdin',None),'search_started',None)
        if native_started is not None:self.search_started=native_started
        fields=line.split()
        if len(fields)>1 and fields[1]=='string':return
        if 'multipv' in fields:
            try:
                if int(fields[fields.index('multipv')+1])!=1:return
            except (ValueError,IndexError):return
        update={}
        for key in ('depth','seldepth','nodes','nps','hashfull','tbhits','time'):
            if key in fields:
                try:update[key]=int(fields[fields.index(key)+1])
                except (ValueError,IndexError):pass
        if 'score' in fields:
            try:
                k=fields.index('score');kind=fields[k+1];value=int(fields[k+2])
                if kind in ('cp','mate'):
                    self.last_info.pop('cp',None);self.last_info.pop('mate',None);update[kind]=value
                    update['score_bound']=fields[k+3] if len(fields)>k+3 and fields[k+3] in ('lowerbound','upperbound') else 'exact'
            except (ValueError,IndexError):pass
        if 'wdl' in fields:
            try:k=fields.index('wdl');update['wdl']=[int(v) for v in fields[k+1:k+4]]
            except ValueError:pass
        if 'pv' in fields:update['pv']=' '.join(normalize_promotion(m) for m in fields[fields.index('pv')+1:fields.index('pv')+65])
        from .telemetry import clean
        elapsed=self.info_received-self.search_started if self.search_started is not None else None
        self.last_update=clean(update,elapsed);self.last_info=clean(self.last_info|update,elapsed)
        if self.info_hook:self.info_hook(self.last_info)

    async def play(self,board,command,clock_budget):
        self.search_started=None
        if self.error:raise self.error
        hang=self.settings['hang_timeout'];chess_deadline=(clock_budget+self.settings['tolerance']) if clock_budget is not None else None
        if chess_deadline is not None and chess_deadline<=0:
            from .clock_audit import timing
            raise EngineFailure('timeout',f'Chess clock and tolerance exhausted before search; budget {clock_budget:.6f}s, tolerance {self.settings["tolerance"]:.6f}s',
                                timing=timing('before_search',0.,chess_deadline))
        position=self.next_search_fen or board.fen()
        self.next_search_fen=None
        hit=self.pondering and self.ponder_position==position
        if hit:
            receipt=getattr(self.search,'receipt',None)
            if self.search.done() or (receipt is not None and receipt.snapshot() is not None):raise EngineFailure('protocol_error','Engine ended pondering before ponderhit/stop')
            self.pondering=False;started=self.search_started=time.perf_counter();sent=await self.send('ponderhit')
        else:
            if self.pondering:await self.stop_ponder()
            self.last_info={};self.last_update={};self.info_position=position;self.search=asyncio.get_running_loop().create_future()
            await self.position(board)
            if self.process and hasattr(self.process.stdout,'arm'):self.search.receipt=self.process.stdout.arm()
            started=self.search_started=time.perf_counter();sent=await self.send(command)
        if isinstance(sent,(int,float)):started=self.search_started=sent
        limit=min(hang,chess_deadline) if chess_deadline is not None else hang
        reason='timeout' if chess_deadline is not None and chess_deadline<=hang else 'hang'
        try:move,finished,ponder=await search_result(self.search,started,limit)
        except asyncio.TimeoutError:
            elapsed=max(0,time.perf_counter()-started)
            from .clock_audit import timing
            raise EngineFailure(reason,f'{reason}: elapsed {elapsed:.6f}s, allowance {limit:.6f}s; command: {command}',
                                timing=timing('deadline',elapsed,limit))
        elapsed=finished-started
        processing_delay=max(0,time.perf_counter()-finished)
        if processing_delay>=.05 or elapsed>limit:
            self.log.append(f'# Clock receipt: {elapsed:.6f}s; processed after {processing_delay:.6f}s; allowance {limit:.6f}s')
        if elapsed<0:raise EngineFailure('protocol_error','Engine replied before the search command was sent')
        if elapsed>limit:
            from .clock_audit import timing
            raise EngineFailure(reason,f'Move took {elapsed:.6f}s, allowance {limit:.6f}s',
                                timing=timing('late_reply',elapsed,limit,processing_delay))
        from .telemetry import clean
        info=clean(self.last_info,elapsed)
        for key in ('cp','mate'):
            if key in info:info[key]*=1 if board.turn else -1
        if 'wdl' in info:info['wdl']=list(info['wdl']) if board.turn else list(reversed(info['wdl']))
        if not board.turn and info.get('score_bound') in ('lowerbound','upperbound'):
            info['score_bound']='upperbound' if info['score_bound']=='lowerbound' else 'lowerbound'
        normalized=normalize_promotion(move)
        try:parsed=board.parse_uci(normalized)
        except ValueError:raise EngineFailure('illegal_move','Illegal bestmove '+move+' in '+board.fen())
        if not parsed or parsed not in board.legal_moves:raise EngineFailure('illegal_move','Illegal bestmove '+move)
        if normalized!=move:self.log.append('# Compatibility: promotion '+move+' accepted as '+normalized)
        self.ponder_candidate=normalize_promotion(ponder) if ponder else None
        return parsed,elapsed,info

    async def position(self,board):
        origin=self.game_origin or board.root().fen(shredder=board.chess960)
        # Both opponents share one append-only command history for this game.
        # A predicted pondering position is a different board, as are moves
        # after takebacks in Player Arena. Always reconstruct those histories.
        if self.game_board is board and self.game_history is not None and len(self.game_history)==len(board.move_stack):
            history=' '.join(self.game_history)
        else:history=' '.join(m.uci() for m in board.move_stack)
        await self.send('position fen '+origin+(' moves '+history if history else ''))

    async def begin_ponder(self,board,command):
        if not self.settings.get('ponder') or not self.ponder_candidate or board.is_game_over():return
        actual=next((k for k in self.options if k.lower()=='ponder'),None)
        if not actual:return
        predicted=board.copy()
        try:predicted.push_uci(self.ponder_candidate)
        except ValueError:return
        self.last_info={};self.last_update={};self.search=asyncio.get_running_loop().create_future();self.ponder_position=predicted.fen();self.info_position=self.ponder_position;self.pondering=True
        await self.position(predicted)
        if self.process and hasattr(self.process.stdout,'arm'):self.search.receipt=self.process.stdout.arm()
        await self.send(command.replace('go ','go ponder ',1))

    async def stop_ponder(self):
        self.pondering=False;await self.send('stop')
        try:await asyncio.wait_for(self.search,self.settings['stop_timeout'])
        except asyncio.TimeoutError:raise EngineFailure('hang','Engine did not stop pondering before stop watchdog')

    async def close(self):
        if self.process and self.process.returncode is None:
            try:
                await self.send('quit');await asyncio.wait_for(self.process.wait(),self.settings.get('stop_timeout',3))
            except Exception:
                try:self.process.kill()
                except ProcessLookupError:pass
        self.job.close()
        if self.process:
            try:await asyncio.wait_for(self.process.wait(),3)
            except Exception:pass
        for t in self.tasks:t.cancel()
        await asyncio.gather(*self.tasks,return_exceptions=True)
        if self.process and hasattr(self.process,'close_pipes'):await self.process.close_pipes()
        for f in (self.search,self.uciok,self.ready):
            if f and f.done() and not f.cancelled():f.exception()
        if self.process_started is not None:self.process_ended=time.time();self.runtime_changed()
        if self.aux_cpu:
            await asyncio.to_thread(self.workspace_pool.release,self.aux_cpu)
            self.aux_cpu=None;self.placement=None

async def discover(profile,settings):
    # Re-discovery is the explicit way to accept a changed executable/network.
    profile={k:v for k,v in profile.items() if k not in ('sha256','fingerprints')}
    e=UciEngine(profile,settings)
    try:
        await e.start()
        from .fingerprints import capture
        result=profile|{'name':profile.get('name') or e.identity.get('name',Path(profile['path']).stem),
                       'options':validated_options(profile.get('options',{}),e.options),'identity':e.identity,'advertised':e.options}
        identity=await asyncio.to_thread(capture,result)
        return result|{'sha256':identity['executable']['sha256'],'fingerprints':identity}
    finally:await e.close()
