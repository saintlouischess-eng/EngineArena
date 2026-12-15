"""Reproducible end-to-end scheduling, clock and durability load test.

Build scripts/scale_fixture.c first. Requires a new folder. No attempt or
rating is imported and this is deliberately not an engine strength test.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from contextlib import closing
import datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

import chess
import psutil
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from arena.runner import Database, Runner
from arena.store import Store

MARKER='scale-proof-settings.json'
OUTCOMES=[('0-1','checkmate',4),('1-0','checkmate',5),('1/2-1/2','threefold_repetition',8)]


def roots():
    positions=[]
    for label,start in [('Fool',''),('Scholar','e2e4 e7e5'),('Repetition','d2d4 d7d5')]:
        board=chess.Board()
        for uci in start.split():
            board.push_uci(uci)
        positions.append({'name':label,'fen':board.fen()})
    return positions


def emit(**values):
    print(json.dumps(dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),**values)),flush=True)


def workspace(path,exe,args):
    config=dict(exe=str(exe),sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),games=args.games,boards=args.boards,
                 recording=args.recording,engine_count=args.engines,reuse=args.reuse)
    marker=path/MARKER
    if path.exists():
        if not args.resume or not marker.is_file() or json.loads(marker.read_text())!=config:
            raise ValueError('A scale proof requires a fresh directory or the exact matching --resume configuration.')
    else:
        path.mkdir()
        marker.write_text(json.dumps(config,indent=2))
    return config


def sizes(path):
    return {k:p.stat().st_size if p.exists() else 0 for k,p in (
        ('database',path/'arena.sqlite3'),('wal',path/'arena.sqlite3-wal'),('pgn',path/'games.pgn'))}|{
        'archives':sum(p.stat().st_size for p in (path/'records').glob('*.eag'))}


def verify(db,tid,expected,mode):
    """Check every official record, opening assignment and two-game pair."""
    got=Counter()
    pairs=0;last=None
    for n,pair,leg,white,black,state,invalid,result,reason,plies,opening in db.execute('''
        SELECT g.number,g.pair_no,g.leg,g.white,g.black,g.state,g.invalid,a.result,a.reason,
          r.plies,json_extract(g.opening,'$.selection') FROM games g
        LEFT JOIN attempts a ON a.id=g.official LEFT JOIN game_records r ON r.aid=g.official
        WHERE g.tid=? ORDER BY g.number''',(tid,)):
        assert n==sum(got.values()) and pair==n//2 and opening==pair%3 and leg==n%2,(n,pair,opening)
        outcome=OUTCOMES[opening]
        assert state=='completed' and not invalid and (result,reason)==outcome[:2],(n,state,reason,result)
        if mode!='classic':
            assert plies==outcome[2],(n,plies)
        if not n%2:
            last=white,black
        else:
            assert last==(black,white)
            pairs+=1
        got[result]+=1
    assert pairs==expected//2
    assert db.execute('SELECT count(*) FROM rc_games').fetchone()[0]==expected
    assert not db.execute('SELECT 1 FROM attempts WHERE ended IS NULL LIMIT 1').fetchone()
    assert not db.execute('PRAGMA foreign_key_check').fetchone()
    return dict(outcomes=dict(got),complete_pairs=pairs)


async def run(args):
    path=args.workspace.resolve();exe=args.fixture.resolve(strict=True)
    if not __debug__:
        raise RuntimeError('Verification requires Python assertions. Omit -O.')
    if args.engines<2 or args.games<2 or args.games%(args.engines*(args.engines-1)):
        raise ValueError('Game count must be a whole number of double round robins')
    config=workspace(path,exe,args)
    started=time.perf_counter();p=psutil.Process()
    db=await Database().open(path)
    runner=Runner(db)
    existing=await db.call('one','SELECT id,state FROM tournaments')
    try:
        if not existing:
            profiles=[dict(name=f'Fixture {i}',path=str(exe),args=[str(i)],threads=1,hash=1,
                     extra_memory_mb=4,id='scale-peer-'+str(i),sha256=config['sha256'])
                      for i in range(1,args.engines+1)]
            settings=dict(format='match' if args.engines==2 else 'round_robin',
                cycles=args.games//(args.engines*(args.engines-1)),concurrency=args.boards,paired=True,
                time_control={'kind':'fischer','seconds':1,'increment':0},
                tolerance=0,overhead=0,retry_limit=0,recording_mode=args.recording)
            if args.reuse:
                settings['reuse_engines']=True
            t=await db.call('create_tournament','UCI scale proof · 1+0',profiles,settings,roots(),backup=False)
            tid=t['id']
        else:
            tid=existing['id']
        already=(await db.call('one','SELECT count(*) n FROM games WHERE official IS NOT NULL'))['n']
        emit(phase='starting',id=tid,already=already,**config)
        if not existing or existing['state']!='completed':
            await db.call('set_state',tid,'running')
        await runner.start()
        last=begin=time.perf_counter()
        last_n=0
        checked_rowid=0
        stopped=False
        seen_peak_rss=0
        while True:
            await asyncio.sleep(.5)
            if runner.error or db.store.failure:
                raise RuntimeError(runner.error or db.store.failure)
            now=time.perf_counter()
            if (path/'pause-after-drain').is_file() and not stopped:
                await runner.pause(tid)
                stopped=True
            if runner.completed+already>=args.games or now-last>=args.interval or stopped:
                t=await db.call('runtime_tournament',tid)
                n=runner.completed
                rss=p.memory_info().rss
                seen_peak_rss=max(seen_peak_rss,rss)
                data=dict(n=n+already,active=len(runner.tasks),max_active=runner.max_active,
                          s=round(now-begin,2),rate=round((n-last_n)/(now-last),2),
                          average=round(n/(now-begin),3),state=t['state'],rss=rss,threads=p.num_threads(),
                          backup=db.store.backup_state['phase'],**sizes(path))
                if hasattr(p,'num_handles'):data['handles']=p.num_handles()
                if hasattr(runner,'pool'):data.update(pool=runner.pool.status())
                if hasattr(db,'metrics'):data.update(metrics=db.metrics())
                emit(phase='playing',**data)
                if t['state']=='completed' and not runner.tasks:break
                if t['state']=='paused' and not runner.tasks:
                    if stopped:return
                    raise RuntimeError(t['note'])
                if now-begin>120 and n==0:raise RuntimeError('No result in first two minutes')
                last=now;last_n=n
                if n:
                    issue=await db.call('one',"""SELECT reason,detail FROM attempts WHERE rowid>? AND ended IS NOT NULL
                      AND reason NOT IN ('checkmate','threefold_repetition','interrupted') ORDER BY rowid DESC LIMIT 1""",(checked_rowid,))
                    if issue:raise RuntimeError(str(issue))
                    checked_rowid=(await db.call('one','SELECT coalesce(max(rowid),0) n FROM attempts'))['n']-args.boards*4
        elapsed=time.perf_counter()-begin
        emit(phase='completed',elapsed=elapsed,peak_sample_rss=seen_peak_rss,active_max=runner.max_active)
    finally:
        t0=time.perf_counter()
        await runner.close()
        emit(phase='closed',seconds=round(time.perf_counter()-t0,4),**sizes(path))
    reopened=time.perf_counter()
    with closing(Store(path)) as s:
        opened=time.perf_counter()-reopened
        assert s.runtime_tournament(tid)['state']=='completed'
        snap=s.snapshot(tid,0,1,compact=True)
        assert snap['official_games']==args.games and snap['complete_pairs']==args.games//2
        assert not s.backup(force=False)
        verify_start=time.perf_counter()
        results=verify(s.db,tid,args.games,args.recording)
        assert (path/'games.pgn').stat().st_size==s.one("SELECT offset FROM exports WHERE stream='games'")['offset']
        report=dict(games=args.games,games_per_second=round((args.games-already)/elapsed,3),
                    seconds_playing=round(elapsed,3),seconds_reopening=round(opened,4),
                    verification_seconds=round(time.perf_counter()-verify_start,3),seconds_total=round(time.perf_counter()-started,3),
                    peak_sample_rss=seen_peak_rss,max_active=runner.max_active,**results,**sizes(path))
        (path/'verified.json').write_text(json.dumps(report,indent=2))
        emit(phase='verified',**report)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture',type=Path)
    parser.add_argument('workspace',type=Path)
    parser.add_argument('--games',type=int,default=600)
    parser.add_argument('--engines',type=int,default=2)
    parser.add_argument('--boards',type=int,default=28)
    parser.add_argument('--interval',type=float,default=10)
    parser.add_argument('--recording',choices=['archive','lean','classic'],default='archive')
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--reuse',action='store_true')
    asyncio.run(run(parser.parse_args()))
