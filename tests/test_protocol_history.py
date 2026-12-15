"""Capture limits must not change UCI commands, clocks or legal move selection."""
import asyncio
from contextlib import closing
from unittest.mock import AsyncMock

import chess
import pytest

from arena.diagnostic_log import DiagnosticLog,LINE_LIMIT
from arena.store import DEFAULTS
from arena.uci import UciEngine
from test_core import profile


def test_diagnostics_protect_fault_evidence_and_account_for_excess_output():
    log=DiagnosticLog(capacity=7)
    original=['> uci','< info string network A','stderr probe failure','> go wtime 150']
    for line in original:log.append(line)
    for i in range(5000):log.append(f'< info depth {i}')
    log.append('< bestmove e2e4')
    log.overflow(3);log.overflow(6);log.overflow(12,stderr=True)
    lines=list(log)
    assert lines[1:]==[*original,'< info depth 4998','< info depth 4999','< bestmove e2e4']
    assert len(log)==8 and log[-1]=='< bestmove e2e4'
    assert '4998 earlier' in lines[0] and '18 queued' in lines[0]
    log.clear()
    log.overflow(6);log.overflow(12,stderr=True)
    log.append('x'*60000)
    assert log[-1]=='x'*LINE_LIMIT and '1 lines clipped' in log[0]
    assert '0 queued' in log[0]


def test_normal_diagnostics_are_returned_in_arrival_order():
    log=DiagnosticLog()
    raw=['< uciok','> go nodes 123','< info depth 9','< info string network','< info depth 10',
         '# Clock receipt: 0.003s','< bestmove e2e4']
    for line in raw:log.append(line)
    assert list(log)==raw and len(log)==len(raw)
    log.clear()
    assert not log and list(log)==[]


@pytest.mark.parametrize('fen,variant,moves',[
    (chess.STARTING_FEN,False,'e2e4 d7d5 e4d5 c7c5 g1f3 b8c6'),
    ('7k/P7/8/8/8/8/8/7K w - - 0 1',False,'a7a8n h8g7'),
    ('4k3/8/8/8/8/8/8/R3K2R w HA - 0 1',True,'e1h1 e8d7'),
])
def test_incremental_commands_preserve_root_moves_and_ponder_branch(fen,variant,moves):
    async def exercise():
        e=UciEngine(profile('Wire'),DEFAULTS)
        try:
            b=chess.Board(fen,chess960=variant)
            e.send=AsyncMock()
            e.game_origin=b.fen(shredder=variant)
            e.game_board=b
            e.game_history=[]
            async def check(board):
                await e.position(board)
                history=' '.join(m.uci() for m in board.move_stack)
                expected='position fen '+board.root().fen(shredder=variant)+(' moves '+history if history else '')
                e.send.assert_awaited_with(expected)
            await check(b)
            for code in moves.split():
                m=b.parse_uci(code)
                san=b.san(m)
                assert b.san_and_push(m)==san
                e.game_history.append(b.peek().uci())
                await check(b)
                if any(b.legal_moves):
                    p=b.copy();p.push(next(iter(b.legal_moves)));await check(p)
                    await check(b)
        finally:e.job.close()
    asyncio.run(exercise())
