import asyncio
import json

import chess
import pytest

from arena.openings import tournament_clocks
from arena.runner import Database, Runner
from test_core import profile


def line(uci_moves, fen=chess.STARTING_FEN, chess960=False):
    board = chess.Board(fen, chess960=chess960)
    moves = uci_moves.split()
    for move in moves:
        board.push_uci(move)
    return {'start_fen': fen, 'moves': moves, 'fen': board.fen()}


def repeating(moves=40):
    return {'kind': 'staged', 'stages': [{'moves': moves, 'seconds': 20, 'increment': 2}], 'repeat': True}


def test_moves_remaining_uses_prescribed_plies_and_each_sides_control():
    settings = {'time_control': repeating(), 'staged_opening_moves': True, 'chess960': False}
    book = line('e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4')
    clocks = tournament_clocks(settings, book, {}, {})
    assert (clocks[chess.WHITE].moves_to_go, clocks[chess.BLACK].moves_to_go) == (36, 37)
    assert clocks[chess.WHITE].remaining == clocks[chess.BLACK].remaining == 20

    root = chess.Board()
    root.push_uci('e2e4')
    root.fullmove_number = 37
    book = line('e7e5 g1f3 b8c6', root.fen())
    fischer = {'time_control': {'kind': 'fischer', 'seconds': 18, 'increment': 1}}
    clocks = tournament_clocks(settings, book, fischer, {'time_control': repeating(10)})
    assert clocks[chess.WHITE].moves == 0 and clocks[chess.WHITE].remaining == 18
    assert clocks[chess.BLACK].moves_to_go == 8 and clocks[chess.BLACK].remaining == 20
    playoff = tournament_clocks(settings, book | {'playoff_time_control': repeating(5)}, fischer, {})
    assert (playoff[chess.WHITE].moves_to_go, playoff[chess.BLACK].moves_to_go) == (4, 3)


@pytest.mark.parametrize('opening,enabled', [
    ({'fen': chess.STARTING_FEN.replace(' 0 1', ' 0 70')}, True),
    ({'fen': chess.STARTING_FEN, 'moves': ['e2e4']}, True),
    ({'fen': chess.STARTING_FEN, 'moves': ['e1e8']}, True),
    (line('e2e4 e7e5 g1f3'), False),
    (line('e2e4 e7e5 g1f3'), None),
])
def test_unknown_history_and_legacy_tournaments_start_fresh(opening, enabled):
    settings = {'time_control': repeating(), 'chess960': False}
    if enabled is not None:
        settings['staged_opening_moves'] = enabled
    clocks = tournament_clocks(settings, opening, {}, {})
    assert all(c.moves_to_go == 40 and c.remaining == 20 for c in clocks.values())


@pytest.mark.parametrize('final,repeat,expected', [
    ({'moves': 1, 'seconds': 10, 'increment': 5}, True, (2, 37, 1)),
    ({'moves': 0, 'seconds': 10, 'increment': 5}, False, (2, 17, None)),
])
def test_book_can_cross_multiple_stages(final,repeat,expected):
    stages = [{'moves':1,'seconds':3,'increment':2},{'moves':1,'seconds':4,'increment':3},final]
    settings = {'time_control':{'kind':'staged','stages':stages,'repeat':repeat},
                'chess960':False,'staged_opening_moves':True}
    book = line('e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4 g8f6')
    for c in tournament_clocks(settings,book,{},{}).values():
        assert (c.stage,c.remaining,c.moves_to_go) == expected


def test_staged_opening_reaches_real_uci_and_history(tmp_path):
    async def run():
        db = await Database().open(tmp_path/'data')
        runner = Runner(db)
        try:
            book = line('e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4')
            players = [profile(name,'ponder',extra=['--transcript',str(tmp_path/f'{name}.log')])
                       for name in ('White','Black')]
            settings = {'format':'match','paired':False,'cycles':1,'ponder':True,'max_plies':2,
                        'time_control':repeating(4),'staged_opening_moves':True}
            tournament = await db.call('create_tournament','Opening clocks',players,settings,[book])
            tid = tournament['id']
            await db.call('set_state',tid,'running')
            await db.call('fill_queue',tid,1)
            waiting, = (await db.call('games',tid))['items']
            assert [(waiting['clocks'][s]['moves'],waiting['clocks'][s]['remaining'])
                    for s in ('white','black')] == [(0,40),(3,20)]
            game = await db.call('claim',tid)
            runner.live[game['aid']] = {'tid':tid,'game':game['id']}
            await runner._game(game,tournament)
            black_commands = (tmp_path/'Black.log').read_text().splitlines()
            white_commands = (tmp_path/'White.log').read_text().splitlines()
            assert 'go wtime 40000 btime 20000 winc 2000 binc 2000 movestogo 1' in black_commands
            assert any(c.startswith('go ponder ') and c.endswith(' movestogo 4') for c in black_commands)
            assert any(c.startswith('go wtime ') and c.endswith(' movestogo 4') for c in white_commands)
            receipts = await db.call('rows','SELECT clocks,elapsed FROM moves WHERE aid=? ORDER BY ply',(game['aid'],))
            assert len(receipts) == 2
            after_black = json.loads(receipts[0]['clocks'])['black']
            assert after_black['moves'] == 0
            assert after_black['remaining'] == pytest.approx(42 - receipts[0]['elapsed'] - tournament['settings']['overhead'])
            finished, = (await db.call('games',tid))['items']
            assert finished['clocks'] == json.loads(receipts[-1]['clocks'])
        finally:
            await runner.close()
    asyncio.run(run())
