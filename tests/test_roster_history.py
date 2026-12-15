"""Archived standings and PGNs must survive extensions, replay, and conversion."""
from contextlib import closing
import hashlib
import json
import sqlite3

import chess
import pytest

from arena import rr_roster
from arena.compact_copy import convert
from arena.pgn_export import OfficialPgnReader
from arena.record_codec import BadRecord
from arena.roster_history import count,verify,game_rows,full_text,write
from arena.store import Store


def pgn(path,tid,rev=None):
    with closing(OfficialPgnReader(path,tid,roster_revision=rev,export_options={'preset':'testing'})) as reader:
        return b''.join(iter(reader.chunk,b''))


def event(store,mode):
    profiles=[{'id':str(i),'name':str(i)} for i in range(5)]
    positions=[{'fen':chess.STARTING_FEN,'name':f'{i} α'} for i in range(150)]
    return store.create_tournament('Round robin',profiles,
        {'format':'round_robin','cycles':10,'recording_mode':mode},positions,backup=False)['id']


def play(store,tid,n):
    store.set_state(tid,'running');store.fill_queue(tid,n)
    for i in range(n):
        g=store.claim(tid)
        store.finish(g['aid'],['1-0','0-1','1/2-1/2'][i%3],'fixture')
    store.set_state(tid,'paused')
    store.export_pending()


@pytest.mark.parametrize('mode',['classic','archive'])
def test_packed_rosters_immutable_export_and_reconversion(tmp_path,mode):
    src=tmp_path/'work';dest=tmp_path/'copy'
    snapshots=[];scores=[]
    with closing(Store(src)) as s:
        tid=event(s,mode)
        play(s,tid,24)
        for remove in ([0],[1]):
            original=pgn(s.path,tid)
            original_settings=s.tournament(tid)['settings']
            entry=[{'id':'new-'+str(remove[0]),'name':'New '+str(remove[0])}]
            view=rr_roster.preview(s,tid,remove,entry,'catch_up','ratings_only')
            rr_roster.change(s,tid,remove,entry,view['expected'],'catch_up','ratings_only')
            revision=len(scores)+1
            frozen=rr_roster.history(s,tid,revision)
            assert frozen['settings']==original_settings
            assert pgn(s.path,tid,revision)==original
            scores.append(original)
            snapshots.append(frozen)
            # Withdrawal and the following admission are two recorded states
            # inside the same atomic roster edit. Preserve both audit views.
            after_removal=rr_roster.history(s,tid,revision+1)
            assert remove[0] not in after_removal['settings']['rr_active_slots']
            scores.append(pgn(s.path,tid,revision+1))
            snapshots.append(after_removal)
            play(s,tid,12)
        assert len(rr_roster.history(s,tid))==4
        assert all(pgn(s.path,tid,i)==score for i,score in enumerate(scores,1))
        logical=count(s.db)
        assert logical==sum(body.count(b'[AttemptId "') for body in scores)
    report=convert(src,dest,workers=1)
    assert report['counts']['rr_revision_games']==logical
    with closing(Store(dest)) as s:
        assert verify(s.db)==logical
        assert s.one('SELECT 1 FROM rr_pages') and not s.one('SELECT 1 FROM rr_revision_games')
        for i,score in enumerate(scores,1):
            assert rr_roster.history(s,tid,i)==snapshots[i-1]
            assert pgn(s.path,tid,i)==score
        settings=s.one('SELECT settings FROM tournaments')['settings']
        assert '_opening_catalog' in settings
        group=s.one('SELECT id FROM games WHERE invalid=0 AND official IS NOT NULL LIMIT 1')
        s.requeue(tid,[group['id']],mode='replacement')
        s.set_state(tid,'running')
        g=s.claim(tid,group['id']);s.finish(g['aid'],'1-0','checkmate');s.set_state(tid,'paused')
        assert all(pgn(s.path,tid,i)==score for i,score in enumerate(scores,1))
        s.delete_tournament(tid,'Round robin')
        for table in ('rr_pages','rr_payloads','rr_revisions','rr_revision_games'):
            assert not s.db.execute('SELECT 1 FROM '+table).fetchone()


def test_shared_pages_are_verified_and_gaps_cannot_shift_game_ids(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=event(s,'archive')
        rows=[(n,f'{n:032x}',f'{n+5:032x}') for n in range(2401)]
        raw=json.dumps({'name':'Before','total':2401,'settings':{'openings':['♜'*250000]}})
        with s.tx():
            write(s.db,tid,1,1234,raw,rows)
            write(s.db,tid,2,1235,raw,rows[:17]+rows[18:])
        assert s.db.execute("SELECT count(*) FROM rr_pages WHERE kind='G'").fetchone()[0]==10
        assert s.db.execute("SELECT count(DISTINCT hash) FROM rr_pages WHERE kind='G'").fetchone()[0]==6
        for r,expected in [(1,rows),(2,rows[:17]+rows[18:])]:
            header=s.one('SELECT body FROM rr_revisions WHERE revision=?',(r,))['body']
            assert full_text(s.db,tid,r,header)==raw
            assert list(game_rows(s.db,tid,r,header))==expected
        s.execute("DELETE FROM rr_pages WHERE kind='G' AND revision=2 AND page=2")
        with pytest.raises(BadRecord):
            list(game_rows(s.db,tid,2,header))
        s.execute("UPDATE rr_payloads SET body=zeroblob(2)")
        with pytest.raises(BadRecord):
            full_text(s.db,tid,2,header)
