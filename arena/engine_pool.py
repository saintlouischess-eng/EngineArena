"""Optional, conservative UCI process reuse for a single fixed CPU match.

Only a pair from this tournament may occupy a slot. Never pool individual
processes across participants, rounds, tournaments, or shared schedules.
Fresh processes are the default and remain the control for rating tests.
"""
from __future__ import annotations

import asyncio
from collections import deque

import chess

from .models import FAILURES
from .uci import EngineFailure

MAX_GAMES=64


def button(engine):
    return next((k for k,v in engine.options.items()
                 if k.casefold()=='clear hash' and v.get('type')=='button'),None)


def ready(engine):
    return (engine.process is not None and engine.process.returncode is None and
            not engine.error and not engine.pondering and button(engine) and
            (engine.search is None or engine.search.done()))


async def reset(engine,settings):
    from .fingerprints import verify
    try:
        await asyncio.to_thread(verify,engine.profile)
    except (ValueError,OSError) as exc:
        raise EngineFailure('configuration_changed',str(exc)) from exc
    if not ready(engine):
        raise EngineFailure('crash','Idle engine exited before its next game')
    engine.settings=settings
    engine.log.clear()
    engine.log.append('# Reusing process for this match. Clearing hash and starting a new game.')
    engine.search=None
    engine.last_info={}
    engine.last_update={}
    engine.info_received=None
    engine.info_position=None
    engine.search_started=None
    engine.ponder_candidate=None
    engine.ponder_position=None
    engine.runtime.update(process_policy='clear_hash',process_reused=True)
    await engine.send('setoption name '+button(engine))
    await engine.send('ucinewgame')
    await engine.ping()
    if engine.error:
        raise engine.error
    engine.match_games=getattr(engine,'match_games',1)+1


async def close_engines(engines):
    if engines:
        await asyncio.gather(*(e.close() for e in engines),return_exceptions=True)


class MatchPool:
    def __init__(self):
        self.idle=deque()
        self.tid=None
        self.reused=0
        self.fallbacks=0
        self.fresh=0

    def status(self):
        return dict(idle_processes=len(self.idle)*2,reused_processes=self.reused,
                    reset_fallbacks=self.fallbacks,fresh_processes=self.fresh,
                    max_games_per_process=MAX_GAMES)

    def cost(self):
        return [{'resource_cost':v[1]} for v in self.idle]

    async def activate(self,tid):
        if self.tid!=tid:
            self.tid=tid
            await self.clear()

    async def clear(self):
        rows=list(self.idle)
        self.idle.clear()
        if rows:
            await close_engines([e for engines,_ in rows for e in engines.values()])

    def enabled(self,g,t):
        return (self.tid==g['tid'] and t['settings'].get('reuse_engines') and
                t['settings']['format']=='match' and g['mode']=='original')

    async def take(self,g,t,profiles):
        if not self.idle or self.tid!=g['tid']:
            return {}
        pair,_=self.idle.popleft()
        engines={chess.WHITE:pair[g['white']],chess.BLACK:pair[g['black']]}
        if (not self.enabled(g,t) or
                any((getattr(e,'placement',None) or None)!=g.get('cpu_assignment',{}).get('white' if color else 'black')
                    for color,e in engines.items()) or
                any(not ready(e) or e.profile!=profiles[color] for color,e in engines.items())):
            await close_engines(engines.values())
            return {}
        return engines

    def reusable(self,g,t,engines,result,reason):
        return bool(self.enabled(g,t) and result!='*' and reason not in FAILURES and
            reason!='manual_adjudication' and len(engines)==2 and
            all(ready(e) and getattr(e,'match_games',1)<MAX_GAMES for e in engines.values()))

    def put(self,g,engines,cost):
        pair={g['white']:engines[chess.WHITE],g['black']:engines[chess.BLACK]}
        self.idle.append((pair,cost))
