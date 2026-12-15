"""A compact copy must be independently usable and leave the original untouched."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

import chess
import pytest

from arena import game_archive, opening_catalog as catalog
from arena.compact_copy import convert, MARKER
from arena.opening_policy import select
from arena.record_codec import BadRecord
from arena.run_settings import openings
from arena.store import Store, SavingError
from test_game_archive import begin, create, play


def make_source(original, *, many=False):
    records=[]
    with closing(Store(original)) as s:
        tid=create(s,'classic',cycles=80)
        for i in range(76 if many else 2):
            s.fill_queue(tid,16)
            g=play(s,tid)
            records.append(g)
        s.set_state(tid,'paused')
        other=create(s,'archive','Packed')
        g=play(s,other,'interrupted','*')
        s.log(g['aid'],['new diagnostic'])
        s.set_state(other,'paused')
        records.append(g)
        last=create(s,'lean','Light')
        records.append(play(s,last))
        s.set_state(last,'paused')
        expected=[s.game_detail(r['id']) for r in records]
        expected_snapshots=[s.snapshot(i) for i in (tid,other,last)]
    return records,expected,expected_snapshots


def filehash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize('workers',[1,2])
def test_mixed_copy_exact_and_independent(tmp_path,workers):
    src=tmp_path/'original'
    dst=tmp_path/'compact'
    games,expected,snaps=make_source(src)
    before=filehash(src/'arena.sqlite3')
    messages=[]
    report=convert(src,dst,workers=workers,notify=lambda **v:messages.append(v))
    assert report['counts']['attempts']==len(games)
    assert messages[-1]['destination']==str(dst)
    assert filehash(src/'arena.sqlite3')==before
    for name in ('games.pgn','interrupted.pgn'):
        assert (dst/name).read_bytes()==(src/name).read_bytes()
    assert not (dst/MARKER).exists()
    with closing(Store(dst)) as compact:
        assert compact.archive_converted
        assert compact.db.execute('SELECT count(*) FROM moves').fetchone()[0]==0
        assert compact.db.execute('SELECT count(*) FROM log_blocks').fetchone()[0]==0
        assert compact.db.execute('SELECT count(*) FROM game_records').fetchone()[0]==len(games)
        for game,detail in zip(games,expected):
            x=compact.game_detail(game['id'])
            assert x['attempts'][0]['moves']==detail['attempts'][0]['moves']
            assert x['attempts'][0]['logs']==detail['attempts'][0]['logs']
        for snap in snaps:
            assert compact.snapshot(snap['id'])['official_games']==snap['official_games']
        assert not compact.backup(force=False)
    assert filehash(src/'arena.sqlite3')==before
    copy2=tmp_path/'second'
    assert convert(dst,copy2,workers=1)['counts']==report['counts']


def test_disconnected_remembered_destination_cannot_leak_into_new_quick_match(tmp_path):
    src=tmp_path/'original';dst=tmp_path/'copied'
    saved={'path':str(tmp_path/'private.pgn'),'enabled':True,'remember':True,'preset':'testing'}
    prefs={'theme':'amber','fontSize':20,'autoPgn':saved}
    fields={'autoPgnPath':saved['path'],'autoPgnEnabled':True,'autoPgnRemember':True,'tcycles':'33'}
    with closing(Store(src)) as s:
        s.execute("INSERT OR REPLACE INTO preferences VALUES('ui',?)",(json.dumps(prefs),))
        s.setup_draft({'revision':0,'value':{'version':1,'fields':fields}})
    report=convert(src,dst,workers=1)
    assert report['external_outputs_disconnected']
    with closing(Store(dst)) as s:
        assert json.loads(s.one("SELECT body FROM preferences WHERE name='ui'")['body'])=={'theme':'amber','fontSize':20}
        assert json.loads(s.one("SELECT body FROM preferences WHERE name='disconnected_auto_pgn'")['body'])==saved
        copied=s.setup_draft()['value']['fields']
        assert copied['tcycles']=='33'
        assert not (copied['autoPgnPath'] or copied['autoPgnEnabled'] or copied['autoPgnRemember'])
        assert json.loads(s.one("SELECT body FROM preferences WHERE name='disconnected_draft_pgn'")['body'])['autoPgnPath']==saved['path']
    with closing(Store(src)) as s:
        assert json.loads(s.one("SELECT body FROM preferences WHERE name='ui'")['body'])==prefs
        assert s.setup_draft()['value']['fields']==fields
    assert not (tmp_path/'private.pgn').exists()


def test_resume_and_refuse_mismatched_source(tmp_path):
    src=tmp_path/'original';dst=tmp_path/'compact'
    games,expected,_=make_source(src,many=True)
    progress=[]
    with pytest.raises(InterruptedError):
        convert(src,dst,workers=1,notify=lambda **v: progress.append(v.get('copied',0)),
                cancel=lambda: max(progress)>=64)
    assert not dst.exists()
    staging=dst.with_name(dst.name+'.ea-building')
    with pytest.raises(SavingError,match='unfinished'):
        Store(staging)
    with (staging/'games.pgn').open('ab') as f:
        f.write(b'partial')
    with closing(Store(src)) as s:
        s.set_concurrency(games[0]['tid'],4)
    with pytest.raises(ValueError):
        convert(src,dst,workers=1)
    assert not dst.exists()
    fresh=tmp_path/'fresh'
    progress=[]
    with pytest.raises(InterruptedError):
        convert(src,fresh,workers=1,notify=lambda **v: progress.append(v.get('copied',0)),
                cancel=lambda: max(progress)>=64)
    with (fresh.with_name(fresh.name+'.ea-building')/'games.pgn').open('ab') as f:
        f.write(b'partial')
    # A restart updates activity and may edit the draft. These are not
    # changes to any game, profile snapshot or recorded test condition.
    with closing(Store(src)) as source:
        source.activity_call('observe')
        source.save_display('{"fontSize":19}')
        source.activity_call('close')
    convert(src,fresh,workers=1)
    assert (fresh/'games.pgn').read_bytes()==(src/'games.pgn').read_bytes()
    with closing(Store(fresh)) as s:
        assert s.activity_call('report')['sessions']==1
        assert s.one("SELECT body FROM preferences WHERE name='ui'")['body']=='{"fontSize":19}'
        for g,detail in zip(games,expected):
            assert s.game_detail(g['id'])['attempts'][0]['moves']==detail['attempts'][0]['moves']


def test_cannot_overwrite_or_copy_live_workspace(tmp_path):
    src=tmp_path/'original';dst=tmp_path/'compact'
    with closing(Store(src)) as s:
        tid=create(s,'classic')
        begin(s,tid)
        with pytest.raises(ValueError,match='drain'):
            convert(src,dst,workers=1)
        assert not dst.exists()
        with pytest.raises(ValueError):
            convert(src,src,workers=1)
        with pytest.raises(ValueError):
            convert(src,src/'another',workers=1)
        dst.mkdir()
        (dst/'untouched').write_text('ok')
        with pytest.raises(ValueError):
            convert(src,dst,workers=1)
        assert (dst/'untouched').read_text()=='ok'


@pytest.mark.parametrize('mode',['classic','archive','lean'])
def test_catalogue_page_order_hash_and_opening_assignments(tmp_path,mode):
    original=tmp_path/'input'
    positions=[{'fen':chess.STARTING_FEN,'name':f'Variation {n} ♔'} for n in range(1803)]
    with closing(Store(original)) as s:
        t=s.create_tournament('Many openings',[{'name':'A'},{'name':'B'}],
            {'recording_mode':mode,'cycles':2100,'opening_order':'random'},positions,backup=False)
        tid=t['id']
        assert t['settings']['openings']==positions
        assert s.runtime_tournament(tid)['opening_count']==len(positions)
        pool=openings(s,tid)
        if mode!='classic':
            assert isinstance(pool,catalog.PageList)
        for idx in range(0,len(positions),47):
            assert pool[idx]==positions[idx]
        if mode!='classic':
            assert len(pool.pages)<=catalog.CACHE_PAGES
        s.set_state(tid,'running');s.fill_queue(tid,40)
        for entry in s.rows('SELECT opening,pair_no FROM games'):
            assert json.loads(entry['opening'])==select(t['settings'],entry['pair_no'],0)|{'competition_stage':'regular'}
        s.set_state(tid,'paused')
        raw=s.one('SELECT settings FROM tournaments WHERE id=?',(tid,))['settings']
        settings_hash=catalog.settings_hash(raw,t['settings'])
    copy=tmp_path/'copy'
    convert(original,copy,workers=1)
    with closing(Store(copy)) as s:
        raw=s.one('SELECT settings FROM tournaments WHERE id=?',(tid,))['settings']
        assert catalog.MARKER in raw
        assert s.tournament(tid)['settings']==t['settings']
        assert catalog.settings_hash(raw,t['settings'])==settings_hash
        assert s.runtime_tournament(tid)['opening_count']==len(positions)
        s.set_concurrency(tid,12)
        changed=s.tournament(tid)['settings']
        assert changed['concurrency']==12
        assert changed['openings']==positions
        raw=s.one('SELECT settings FROM tournaments WHERE id=?',(tid,))['settings']
        assert catalog.settings_hash(raw,changed)!=settings_hash
        s.execute('UPDATE opening_catalog SET body=? WHERE page=1',(b'torn page',))
        with pytest.raises(BadRecord):
            s.tournament(tid)
