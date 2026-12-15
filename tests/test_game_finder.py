"""Focused queries must work on both representations and retain exact replay links."""
import asyncio
from contextlib import closing
import io
import json
import sqlite3
import chess.pgn
import pytest
from aiohttp.test_utils import TestClient,TestServer

from arena.store import Store
from arena.server import create_app
from arena.game_finder import read,pair,mark
from arena.compact_copy import convert
from test_game_archive import create,play


def population(s,mode):
    profiles=[{'name':v,'id':str(i)} for i,v in enumerate(['Rook','Castle','Rook','Élan','Knight'])]
    tid=s.create_tournament('Find',profiles,{'format':'round_robin','recording_mode':mode,
        'cycles':6,'opening_order':'random','schedule_order':'shuffle'},backup=False)['id']
    s.set_state(tid,'running');s.fill_queue(tid,140)
    i=0
    while g:=s.claim(tid):
        s.finish(g['aid'],('0-1','1-0','1/2-1/2')[i%3],'timeout' if i%7==0 else 'fixture')
        i+=1
    s.set_state(tid,'paused')
    return tid


def pages(s,tid,**kw):
    found=[]
    args=dict(kw)
    while True:
        response=read(s.path,tid,args)
        assert len(response['items'])<=40
        found.extend(response['items'])
        if not response['more']:break
        args.update(response['next'])
    return found


def test_cross_block_filters_are_exact_even_after_replacement_or_rollback(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s,'classic',cycles=301)
        with s.tx():
            for at in range(602):
                gid=f'{at+1:032x}';aid=f'{at+1001:032x}'
                result=('1-0','0-1','1/2-1/2')[at%3]
                reason='stalemate' if result=='1/2-1/2' else 'checkmate'
                s.db.execute("""INSERT INTO games(id,tid,number,pair_no,leg,a,b,white,black,opening,state)
                   VALUES(?,?,?,?,?,0,1,?,?,?,?)""",(gid,tid,at+1000,500+at//2,at%2,at%2,1-at%2,'{}','completed'))
                s.db.execute("INSERT INTO attempts(id,gid,seq,mode,result,reason,started,ended) VALUES(?,?,1,'original',?,?,0,1)",
                             (aid,gid,result,reason))
                s.db.execute("UPDATE games SET official=? WHERE id=?",(aid,gid))
        def check():
            expected=[dict(r) for r in s.db.execute('''SELECT g.number,a.reason,a.result,g.white,g.black
                   FROM games g JOIN attempts a ON g.official=a.id
                   WHERE g.tid=? AND g.invalid=0 ORDER BY g.number DESC''',(tid,))]
            for reason in ('checkmate','stalemate','manual_adjudication'):
                got=pages(s,tid,reason=reason)
                assert [r['number'] for r in got]==[r['number'] for r in expected if r['reason']==reason]
            for seat in (0,1):
                got=pages(s,tid,first=seat,result='win')
                assert [r['number'] for r in got]==[r['number'] for r in expected
                  if (r['white']==seat and r['result']=='1-0') or (r['black']==seat and r['result']=='0-1')]
        check()
        with s.tx():
            s.db.execute("UPDATE games SET invalid=1 WHERE number IN (1023,1280,1536)")
            s.db.execute("UPDATE attempts SET reason='manual_adjudication' WHERE gid IN (SELECT id FROM games WHERE number=1231)")
            s.db.execute('UPDATE games SET number=3497 WHERE number=1231')
        assert read(s.path,tid,{'reason':'manual_adjudication'})['items'][0]['number']==3497
        check()
        with pytest.raises(RuntimeError):
            with s.tx():
                s.db.execute("UPDATE attempts SET reason='fifty_moves'")
                raise RuntimeError()
        assert not read(s.path,tid,{'reason':'fifty_moves'})['items']
        check()
        with s.tx():
            s.db.execute("DELETE FROM finder_blocks")
            from arena.game_finder import backfill
            backfill(s.db)
        check()


def test_large_roster_preserves_deep_links_and_hash_number_lookup(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s,'archive')
        with s.tx():
            s.db.executemany("INSERT INTO participants(tid,slot,profile) VALUES(?,?,?)",
                   ((tid,k,json.dumps({'name':'Clone '+str(k)})) for k in range(2,1150)))
        roster=read(s.path,tid,{'view':'roster','first':'1100','second':'1102'})
        assert roster['more'] and len(roster['players'])==1000
        assert [p['slot'] for p in roster['players'][:2]]==[1100,1102]
        assert read(s.path,tid,{'view':'roster','q':'#1103'})['players']==[{'slot':1102,'name':'Clone 1102'}]
        with pytest.raises(ValueError):read(s.path,tid,{'view':'roster','first':'2000'})


@pytest.mark.parametrize('mode',['classic','archive'])
def test_query_orientation_duplicate_names_and_stable_paging(tmp_path,mode):
    with closing(Store(tmp_path)) as s:
        tid=population(s,mode)
        players=read(s.path,tid,{'view':'roster','q':'éL'})
        assert players['players']==[{'slot':3,'name':'Élan'}]
        rows=pages(s,tid)
        assert [x['number'] for x in rows]==list(range(119,-1,-1))
        assert len({x['id'] for x in rows})==120
        for a in range(5):
            my=[r for r in rows if a in (r['white'],r['black'])]
            assert pages(s,tid,first=str(a))==my
            wins=[r for r in my if (r['white']==a and r['result']=='1-0') or (r['black']==a and r['result']=='0-1')]
            assert pages(s,tid,first=a,result='win')==wins
            vs=(a+1)%5
            assert pages(s,tid,first=a,second=vs,color='black')==[r for r in my if r['white']==vs and r['black']==a]
        assert pages(s,tid,reason='failed')==[r for r in rows if r['reason']=='timeout']
        assert pages(s,tid,number='1')==[rows[-1]]
        assert len(pages(s,tid,pair='60'))==2
        for bad in [dict(first='-1'),dict(first='9'),dict(first='garbage'),dict(number='0'),
                    dict(first=1,second=1),dict(result='win'),dict(color='yellow'),dict(before=str(2**64))]:
            with pytest.raises(ValueError):
                read(s.path,tid,bad)


def test_pair_export_ignores_diagnostics_and_note_is_not_in_pgn(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s);one=play(s,tid)
        first=pair(s.path,tid,1)
        assert not first['complete'] and first['matched']
        with pytest.raises(ValueError):pair(s.path,tid,1,True)
        two=play(s,tid)
        from arena.game_moves import completion
        summary=completion(s.path,tid)
        assert summary['last_game']==two['id'] and summary['last_attempt']==two['aid']
        before=pair(s.path,tid,1,True)
        checked=pair(s.path,tid,1)
        assert checked['first_engine_score']==1 and sum(g['plies'] for g in checked['games'])==14
        assert all(g['last_san']=='Qxf7#' for g in checked['games'])
        for g in checked['games']:assert chess.Board(g['fen']).is_checkmate()
        n=s.one("SELECT count(*) n FROM rc_games")['n']
        s.set_state(tid,'paused');s.requeue(tid,[one['id']],mode='diagnostic')
        s.set_state(tid,'running')
        replacement=s.claim(tid,one['id'])
        s.finish(replacement['aid'],'0-1','timeout')
        s.set_state(tid,'paused')
        with pytest.raises(ValueError):
            s.mark_attempt(tid,two['id'],one['aid'],{'saved':True})
        for attempt in (one['aid'],replacement['aid']):
            s.mark_attempt(tid,one['id'],attempt,{'saved':True,'note':'private ♞ <tag>'})
        assert pair(s.path,tid,1,True)==before
        assert 'private' not in before
        assert s.one("SELECT count(*) n FROM rc_games")['n']==n
        pgn=io.StringIO(before)
        for game in [one,two]:
            parsed=chess.pgn.read_game(pgn)
            assert not parsed.errors and parsed.headers['AttemptId']==game['aid']
            assert parsed.end().board().is_checkmate()
        assert chess.pgn.read_game(pgn) is None
        bookmarks=pages(s,tid,marked='1')
        assert [r['is_official'] for r in bookmarks]==[False,True]
        assert bookmarks[0]['attempt']==replacement['aid']
        assert all(a['bookmark']['note']=='private ♞ <tag>' for a in s.game_detail(one['id'])['attempts'])
        assert len(pages(s,tid,marked='1',result='loss',first=one['white']))==1
    copy=tmp_path.parent/(tmp_path.name+'.verified')
    convert(tmp_path,copy,workers=1)
    with closing(Store(copy)) as s:
        assert len(pages(s,tid,marked='1'))==2
        assert pair(s.path,tid,1,True)==before
        s.mark_attempt(tid,one['id'],replacement['aid'],{'saved':False})
        assert len(pages(s,tid,marked='1'))==1
        s.delete_tournament(tid,'Archive games')
        assert not s.one('SELECT 1 FROM game_marks')


def test_finder_http_and_ambiguous_attempts(tmp_path):
    async def run():
        with closing(Store(tmp_path)) as s:
            tid=create(s)
            g=play(s,tid);play(s,tid);s.set_state(tid,'paused')
        prefix=f'/api/tournaments/{tid}'
        app=await create_app(tmp_path,'marks')
        async with TestClient(TestServer(app),headers={'X-Arena-Token':'marks'}) as c:
            assert (await c.get(prefix+'/finder?view=roster')).status==200
            r=await c.get(prefix+'/opening-pair/1?export=pgn')
            assert r.content_type=='application/x-chess-pgn' and 'opening-pair-1.pgn' in r.headers['Content-Disposition']
            url=prefix+'/games/'+g['id']+'/bookmark/'+g['aid']
            assert (await c.post(url,json={'saved':True,'note':'Note'})).status==200
            assert (await c.post(url,json={'saved':True,'note':'long'*800})).status==400
            assert (await c.post(url,json={'saved':'true'})).status==400
            output=await (await c.get(prefix+'/finder?marked=1')).json()
            assert len(output['items'])==1 and output['items'][0]['note']=='Note'
            assert (await c.get(prefix+'/opening-pair/0')).status==400
    asyncio.run(run())
