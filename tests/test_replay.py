"""Inspect one attempt without reloading every engine transcript."""
from contextlib import closing
import asyncio
import json
from unittest.mock import patch

import chess
import pytest
from aiohttp.test_utils import TestServer,TestClient

from arena import replay
from arena.server import create_app
from arena.store import Store
from test_game_archive import create,play,begin
from test_pgn_readable import make_game,parse


def test_replay_has_verified_history_and_named_seats(tmp_path):
    b=chess.Board()
    history='e2e4 c7c5 g1f3'.split()
    for move in history:b.push_uci(move)
    with closing(Store(tmp_path)) as s:
        t,g=make_game(s,{'fen':b.fen(),'moves':history})
        data=replay.read(s.path,g['id'])
        assert data['white_name']=='White "quoted"' and data['black_name']=='Black – unicode'
        assert data['book']==3 and [r['uci'] for r in data['moves'][:3]]==history
        assert data['root']==chess.STARTING_FEN and not data['warning']
        assert data['moves'][2]['fen']==b.fen()
        assert data['moves'][3]['ply']==1 and data['moves'][3]['elapsed']==3.904174
        assert data['moves'][3]['info']['cp']==57
        assert data['attempts'][0]['official']
        assert 'path' not in data and 'settings' not in data
        opening={'fen':b.fen(),'moves':['d2d4']}
        s.execute("update games set opening=? where id=?",(json.dumps(opening),g['id']))
        older=replay.read(s.path,g['id'])
        assert older['warning'] and older['book']==0
        assert older['root']==b.fen() and len(older['moves'])==2


def test_default_is_official_and_diagnostic_is_explicit(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s);g=play(s,tid);other=play(s,tid)
        s.mark_attempt(tid,g['id'],g['aid'],{'note':'private idea','saved':True})
        s.set_state(tid,'paused')
        s.requeue(tid,[g['id']],mode='diagnostic')
        s.set_state(tid,'running')
        diagnostic=begin(s,tid)
        assert diagnostic['id']==g['id']
        assert replay.read(s.path,g['id'])['selected']==diagnostic['aid']
        with pytest.raises(ValueError):replay.pgn(s.path,g['id'],diagnostic['aid'])
        s.finish(diagnostic['aid'],'1-0','checkmate')
        with patch.object(replay,'recent_log',wraps=replay.recent_log) as log:
            payload=replay.read(s.path,g['id'])
            log.assert_called_once()
        assert payload['selected']==g['aid']
        a,b=payload['attempts']
        assert a['bookmark']['note']=='private idea' and 'logs' not in b and 'bookmark' not in b
        saved=replay.pgn(s.path,g['id'],g['aid'])
        assert 'private idea' not in saved
        assert parse(saved).headers['OfficialAtExport']=='yes'
        record=replay.read(s.path,g['id'],diagnostic['aid'])
        assert record['selected']==diagnostic['aid'] and not record['attempts'][-1]['official']
        assert 'logs' not in record['attempts'][0]
        pgn=parse(replay.pgn(s.path,g['id'],diagnostic['aid']))
        assert pgn.headers['OfficialAtExport']=='no' and pgn.headers['AttemptMode']=='diagnostic'
        with pytest.raises(ValueError):replay.read(s.path,g['id'],other['aid'])
        with pytest.raises(ValueError):replay.pgn(s.path,g['id'],other['aid'])


@pytest.mark.parametrize('mode',['classic','archive'])
def test_line_is_verified_from_before_the_search_and_never_applied(tmp_path,mode):
    with closing(Store(tmp_path)) as s:
        tid=create(s,mode)
        g=s.claim(tid);b=chess.Board()
        for i,(move,pv) in enumerate([('e4','d2d4 g8f6 d2d3'),('e5','e7e5 g1f3 b8c6'),('Bc4','e7e5')],1):
            m=b.parse_san(move);b.push(m)
            s.move(g['aid'],i,m.uci(),move,b.fen(),.04,{},dict(pv=pv,depth=7))
        s.finish(g['aid'],'1/2-1/2','fixture')
        original=s.db.total_changes
        line=lambda n:replay.variation(s.path,g['id'],g['aid'],n)
        first=line(1)
        assert first['root']==chess.STARTING_FEN
        assert not first['matches'] and first['incomplete']
        assert [m['san'] for m in first['steps']]==['d4','Nf6']
        assert line(2)['matches'] and [m['label'] for m in line(2)['steps']]==['1…','2.','2…']
        assert [m['san'] for m in line(2)['steps']]==['e5','Nf3','Nc6']
        assert line(3)['steps']==[] and line(3)['incomplete']
        with pytest.raises(ValueError):line(0)
        with pytest.raises(ValueError):line(4)
        assert s.db.total_changes==original
        assert replay.read(s.path,g['id'])['moves'][-1]['fen']==b.fen()


def test_time_forfeit_legacy_messages_labeled_without_changing_pgn():
    from arena.clock_audit import receipt,headers
    attempt=dict(reason='timeout',result='1-0',detail='Move took 0.000785s, allowance 0.000520s')
    data=receipt(attempt)
    assert data['side']=='black' and data['legacy'] and data['kind']=='late_reply'
    assert data['late_by']==pytest.approx(.000265)
    assert headers(attempt)=={}
    attempt['detail']='timeout: elapsed 0.003549s, allowance 0.001862s; command: go btime 1'
    time=receipt(attempt)
    assert time['kind']=='deadline' and time['late_by'] is None
    attempt['detail']='no usable time was recorded'
    assert receipt(attempt) is None


def test_replay_api_includes_attempt_export_and_rejects_mismatched_attempts(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s);g=play(s,tid);other=play(s,tid)
        s.set_state(tid,'paused')
    async def run():
        app=await create_app(tmp_path,'private')
        async with TestClient(TestServer(app),headers={'X-Arena-Token':'private'}) as client:
            url='/api/games/'+g['id']+'/replay'
            base=await client.get(url)
            assert (await base.json())['selected']==g['aid']
            r=await client.get(url+'?attempt='+g['aid']+'&variation=2')
            assert (await r.json())['steps'][0]['san']=='e5'
            resp=await client.get(url+'?attempt='+g['aid']+'&export=pgn')
            assert resp.content_type=='application/x-chess-pgn'
            assert parse(await resp.text()).headers['OfficialAtExport']=='yes'
            for ending in ['','&variation=1','&export=pgn']:
                assert (await client.get(url+'?attempt='+other['aid']+ending)).status==400
    asyncio.run(run())
