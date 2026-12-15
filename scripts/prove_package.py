"""Exercise an actual packaged worker through its authenticated localhost API.

Only use the compiled scale_fixture.c as the peer. The two profiles and every
game are created by the application in a new test workspace. No database rows
are inserted by this script. To stop at a clean boundary, place a file called
pause-after-drain in that workspace, then remove it before using --resume.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError

import psutil

from scale_proof import roots,sizes,emit,verify

MARKER='packaged-scale.json'
NAME='Engine Arena · synthetic UCI endurance test'


def checksum(path):
    with path.open('rb') as fd:return hashlib.file_digest(fd,'sha256').hexdigest()


class Client:
    def __init__(self,folder,worker):
        self.folder=folder
        self._proc=None
        self._auth=None
        self._opener=build_opener(ProxyHandler({}))
        self.worker=worker

    def api(self,route,body=None):
        if self._proc.poll() is not None:raise RuntimeError('The test worker exited unexpectedly')
        data=json.dumps(body).encode('utf-8') if body is not None else None
        url='http://127.0.0.1:'+str(self._auth['port'])+'/api/'+route
        try:
            with self._opener.open(Request(url,headers={'Content-Type':'application/json',
                      'X-Arena-Token':self._auth['token']},data=data),timeout=120) as response:
                return json.load(response)
        except HTTPError as exc:
            raise RuntimeError(f'Engine Arena returned {exc.code} on {route}: '+exc.read(512).decode('utf-8','replace')) from None

    def __enter__(self):
        # Never delete another worker's readiness file, even after a crash.
        import uuid
        self.ready=self.folder/('qa-connection-'+uuid.uuid4().hex+'.json')
        args=[str(self.worker),'--data',str(self.folder),'--ready',str(self.ready)]
        self._log=(self.folder/'packaged-worker.log').open('ab')
        self._proc=subprocess.Popen(args,cwd=self.worker.parent,stdout=self._log,stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.ps=psutil.Process(self._proc.pid)
        try:
            while self._proc.poll() is None:
                if self.ready.is_file():
                    self._auth=json.loads(self.ready.read_text(encoding='utf-8-sig'))
                    assert self._auth['pid']==self._proc.pid
                    status=self.api('status?compact=1')
                    assert Path(status['data_folder']).samefile(self.folder)
                    return self
                time.sleep(.1)
            raise RuntimeError('Worker did not start. Check packaged-worker.log')
        except BaseException:
            self.__exit__(None,None,None)
            raise

    def __exit__(self,*exc):
        try:
            if self._proc.poll() is None and self._auth and self._auth.get('pid')==self._proc.pid:
                self.api('shutdown',{})
                code=self._proc.wait(timeout=1800)
                if code:raise RuntimeError('The worker exited with status '+str(code))
        finally:
            self._log.close()
            self.ready.unlink(missing_ok=True)


def begin(c,args,config):
    if args.resume:
        data=c.api('tournaments')
        assert len(data)==1 and data[0]['name']==NAME
        tid=data[0]['id']
        assert all(Path(row['path']).samefile(args.fixture) for row in c.api('profiles')['items'])
    else:
        assert not c.api('tournaments')
        profiles=[]
        for player in range(1,config.get('engine_count',2)+1):
            p=c.api('profiles',dict(name=f'Fixture {player}',path=str(args.fixture),args=[str(player)],threads=1,
                    hash=1,extra_memory_mb=4,options={},discover=True))
            if (p.get('identity') or {}).get('name')!=f'Scale Fixture {player}':
                raise ValueError('Run only with the compiled Engine Arena scale fixture.')
            profiles.append(p['id'])
            if player%100==0:emit(phase='profiles',discovered=player)
        t=c.api('tournaments',dict(name=NAME,profiles=profiles,settings=config['settings'],openings=roots()))
        tid=t['id']
    info=c.api('tournaments/'+tid+'?compact=1&limit=2')
    assert info['total']==config['games'] and info['state'] in ('paused','completed')
    assert info['settings']['concurrency']==args.boards and info['settings']['time_control']['seconds']==1
    assert bool(info['settings'].get('reuse_engines'))==args.reuse
    if info['state']!='completed':
        c.api('tournaments/'+tid+'/action',{'action':'start'})
    return tid,info['official_games']


def run(args):
    if not __debug__:raise RuntimeError('Enable assertions for verification.')
    worker=args.worker.resolve(strict=True)
    args.fixture=args.fixture.resolve(strict=True)
    folder=args.workspace.resolve()
    if not 2<=args.engines<=1000:
        raise ValueError('Choose between 2 and 1,000 test profiles.')
    per_cycle=args.engines*(args.engines-1)
    if args.games<per_cycle or args.games%per_cycle or not 1<=args.boards<=128 or not .5<=args.interval<=300:
        raise ValueError('Choose a whole number of paired cycles, 1–128 boards and a 0.5–300 second sample period')
    if args.engines!=2 and args.reuse:
        raise ValueError('Process reuse is available for two-engine matches only.')
    if worker.name.lower()!='arenaworker.exe' or args.fixture.name.lower()!='scale-fixture.exe':
        raise ValueError('Expected ArenaWorker.exe and scale-fixture.exe')
    config=dict(worker_sha256=checksum(worker),fixture_sha256=checksum(args.fixture),games=args.games,settings=dict(
         format='match' if args.engines==2 else 'round_robin',paired=True,cycles=args.games//per_cycle,concurrency=args.boards,
         recording_mode=args.recording,reuse_engines=args.reuse,retry_limit=0,overhead=0,tolerance=0,
         time_control=dict(kind='fischer',seconds=1,increment=0)))
    if args.engines>2:config['engine_count']=args.engines
    if args.resume:
        if not (folder/MARKER).is_file() or json.loads((folder/MARKER).read_text())!=config:
            raise ValueError('Resume requires the matching test worker, fixture, workspace and configuration')
        if (folder/'pause-after-drain').exists():
            raise ValueError('Remove pause-after-drain before resuming this test.')
    else:
        folder.mkdir(parents=True,exist_ok=False)
        (folder/MARKER).write_text(json.dumps(config,indent=2))
    start=time.perf_counter()
    with Client(folder,worker) as c:
        tid,already=begin(c,args,config)
        emit(phase='started',completed_before=already,**config)
        previous=begin_time=time.perf_counter()
        prior=already
        max_active=peak_rss=0
        close_requested=False
        while True:
            if (folder/'pause-after-drain').is_file() and not close_requested:
                c.api('tournaments/'+tid+'/action',{'action':'pause'})
                close_requested=True
            query_start=time.perf_counter()
            status=c.api('status?compact=1')
            snap=c.api('tournaments/'+tid+'?compact=1&limit=2')
            now=time.perf_counter()
            if status['error'] or snap.get('saving_error'):raise RuntimeError(status['error'] or snap['saving_error'])
            count=snap['official_games']
            assert prior<=count<=args.games
            metrics=status['durability']
            assert not any(v['failed'] for v in metrics.values())
            rss=c.ps.memory_info().rss
            peak_rss=max(peak_rss,rss)
            max_active=max(max_active,status['max_active_games'])
            elapsed=now-begin_time
            emit(phase='playing',n=count,active=status['active_games'],max_active=max_active,
                 seconds=round(elapsed,3),rate=round((count-prior)/(now-previous),3),
                 average=round((count-already)/max(.001,elapsed),3),state=snap['state'],rss=rss,
                 handles=c.ps.num_handles() if hasattr(c.ps,'num_handles') else None,
                 status_ms=round((now-query_start)*1000,2),backup=status['backup']['phase'],
                 metrics=metrics,pool=status['processes'],**sizes(folder))
            if snap['state']=='completed' and not status['active_games']:break
            if snap['state']=='paused' and not status['active_games']:
                if close_requested:
                    emit(phase='paused',n=count)
                    return
                raise RuntimeError('Unexpected pause: '+snap.get('note',''))
            if elapsed>120 and count==already:raise RuntimeError('No completed games after two minutes')
            previous,prior=now,count
            # Avoid extending the final sample by an entire reporting interval.
            near=(args.games-count)<max(100,60*args.interval)
            time.sleep(min(1.,args.interval) if near else args.interval)
        proof=c.api('tournaments/'+tid+'/coverage?limit=2')
        assert proof['official']==args.games and proof['pairs']==args.games//2 and not proof['faults']
        assert proof['complete_links']==per_cycle//2 and not proof['unmatched']
        eligible=2*args.games//args.engines
        assert all(p['games']==eligible and p['completed_opponents']==args.engines-1 for p in proof['entries'])
        identities=set()
        while len(identities)<args.engines:
            estimate=c.api('rating-center?category=bullet&offset='+str(len(identities)))
            assert estimate['total']==args.engines and estimate['items']
            for entry in estimate['items']:
                assert entry['id'] not in identities and entry['games']==eligible
                identities.add(entry['id'])
        assert len(identities)==args.engines
        emit(phase='field',entrants=len(identities),rated_games_per_entrant=eligible,matchups=proof['complete_links'])
        stop=time.perf_counter()
    shutdown_seconds=time.perf_counter()-stop
    emit(phase='closed',seconds=round(shutdown_seconds,3))
    closed=time.perf_counter()
    with Client(folder,worker) as c:
        reopen=time.perf_counter()-closed
        snap=c.api('tournaments/'+tid+'?compact=1&limit=2')
        assert snap['state']=='completed' and snap['official_games']==args.games
        assert snap['complete_pairs']==args.games//2
        last=c.api('tournaments/'+tid+'/finder?number='+str(args.games))
        assert len(last['items'])==1
        item=last['items'][0]
        replay=c.api('games/'+item['id']+'/replay?attempt='+item['attempt'])
        assert replay['selected']==item['attempt'] and replay['moves']
        idle=time.perf_counter()
    idle=time.perf_counter()-idle
    emit(phase='reopened',seconds=round(reopen,3),idle_close=round(idle,3))
    verified=time.perf_counter()
    with closing(sqlite3.connect((folder/'arena.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        results=verify(db,tid,args.games,args.recording)
        measures={'attempts':db.execute('SELECT count(*) FROM attempts').fetchone()[0],
              'active':db.execute("SELECT count(*) FROM attempts WHERE ended IS NULL").fetchone()[0],
              'runner_samples':db.execute('SELECT count(*) FROM attempt_engines').fetchone()[0]}
        assert not measures['active']
        if not args.resume:assert measures['attempts']==args.games and measures['runner_samples']==2*args.games
        assert db.execute("SELECT offset FROM exports WHERE stream='games'").fetchone()[0]==(folder/'games.pgn').stat().st_size
    report=dict(**config,**results,**measures,**sizes(folder),peak_sample_rss=peak_rss,max_active=max_active,
        elapsed_seconds=elapsed,close=shutdown_seconds,reopen=reopen,idle_close=idle,
        already=already,verify_seconds=time.perf_counter()-verified,wall_seconds=time.perf_counter()-start,
        tested_games_per_second=(args.games-already)/elapsed,pool=status['processes'],durability=metrics,
        rated_profiles=len(identities),matchups=proof['complete_links'],games_per_entrant=eligible)
    (folder/'verified.json').write_text(json.dumps(report,indent=2))
    emit(phase='verified',games=args.games,seconds=round(report['wall_seconds'],3),outcomes=report['outcomes'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('worker',type=Path)
    parser.add_argument('fixture',type=Path)
    parser.add_argument('workspace',type=Path)
    parser.add_argument('--games',type=int,default=600)
    parser.add_argument('--engines',type=int,default=2,help='Distinct fixture profiles. Use N*(N-1) games per cycle.')
    parser.add_argument('--boards',type=int,default=28)
    parser.add_argument('--recording',choices=('archive','lean','classic'),default='archive')
    parser.add_argument('--interval',type=float,default=30)
    parser.add_argument('--reuse',action='store_true')
    parser.add_argument('--resume',action='store_true')
    run(parser.parse_args())
