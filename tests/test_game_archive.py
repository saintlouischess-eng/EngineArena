"""Completed history must preserve the exact data through packing and recovery."""
from contextlib import closing
import io
import json
from pathlib import Path
import shutil
import sqlite3
from unittest.mock import patch

import chess
import chess.pgn
import pytest

from arena import game_archive as ga, archive_recovery, record_codec
from arena.game_moves import read_moves
from arena.log_storage import read
from arena.storage import inventory,snapshots
from arena.store import Store,SavingError
from arena.trends import game_series


def create(s, mode='archive', name='Archive games',cycles=12):
    tid=s.create_tournament(name,[
        {'name':'Alpha','id':'alpha','threads':1,'hash':16},
        {'name':'Beta','id':'beta','threads':1,'hash':16}],
        {'cycles':cycles, 'recording_mode':mode},backup=False)['id']
    s.set_state(tid,'running')
    s.fill_queue(tid,min(32,cycles*2))
    return tid


def begin(s,tid):
    g=s.claim(tid)
    aid=g['aid']
    s.log(aid,['> uci','< id name Alpha','< uciok','stderr note', '# 棋'])
    board=chess.Board()
    for ply,m in enumerate('e4 e5 Bc4 Nc6 Qh5 Nf6 Qxf7#'.split(),1):
        mv=board.parse_san(m);board.push(mv)
        clocks={'white':{'remaining':30-ply*.0964},'black':{'remaining':2.008},'exact':0.1+0.2}
        info={'depth':ply,'nodes':1253*ply,'nps':302219,'cp':ply-3,'time':30,'pv':mv.uci()}
        s.move_batch([(aid,ply,mv.uci(),m,board.fen(),.030518217625431,clocks,info,
            ['> position fen '+board.fen(),'> go wtime 20','< info depth '+str(ply),'< bestmove '+mv.uci()])])
    return g


def play(s,tid,reason='checkmate',result='1-0'):
    g=begin(s,tid)
    s.finish(g['aid'],result,reason);s.export_pending()
    return g


def record_from(path,aid):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as q:
        return ga.find(q,aid)


def test_archive_roundtrip_and_legacy_unchanged(tmp_path):
    s=Store(tmp_path);tid=create(s)
    g=begin(s,tid);aid=g['aid']
    before=s.game_detail(g['id'])['attempts'][0]
    live_page=read_moves(s.path,g['id'],after=3,limit=2)
    raw_moves=[tuple(r) for r in ga.move_source(s.db,aid)]
    raw_logs=list(ga.log_source(s.db,aid))
    assert s.one('SELECT count(*) n FROM moves')['n']==7
    s.finish(aid,'1-0','checkmate')
    assert not s.db.execute('SELECT 1 FROM log_blocks').fetchone()
    assert not s.db.execute('SELECT 1 FROM moves').fetchone()
    assert not s.db.execute('SELECT 1 FROM log_backlog').fetchone()
    rec=ga.find(s.db,aid)
    assert list(rec.moves())==raw_moves
    assert [tuple(r) for r in raw_logs]==list(rec.logs())
    assert list(rec.logs(True))==list(rec.logs())[::-1]
    assert read(s.db,aid,1000)==before['logs']
    archived=s.game_detail(g['id'])['attempts'][0]
    assert archived['moves']==before['moves']
    assert read_moves(s.path,g['id'],after=3,limit=2)['items']==live_page['items']
    assert read_moves(s.path,g['id'],after='last')['items'][0]['san']=='Qxf7#'
    assert game_series(s.path,tid,1)['points']
    assert s.pgn(aid)==rec.pgn()
    s.export_pending()
    assert (tmp_path/'games.pgn').read_bytes()==s.pgn(aid).encode()
    assert 'Qxf7#' in s.export_official(tid)
    for reason in ['interrupted','timeout']:
        play(s,tid,reason,'*' if reason=='interrupted' else '0-1')
    s.set_state(tid,'paused')
    assert s.snapshot(tid)['official_games']==2
    assert s.snapshot(tid)['complete_pairs']==1
    expected=[(tmp_path/name).read_bytes() for name in ('games.pgn','interrupted.pgn')]
    s.backup()
    assert rec.pgn()==record_from(s.backup_file,aid).pgn()
    s.close()
    (tmp_path/'games.pgn').unlink()
    (tmp_path/'interrupted.pgn').write_text('t')
    with closing(Store(tmp_path)) as s:
        assert [ (tmp_path/name).read_bytes() for name in ('games.pgn','interrupted.pgn') ]==expected
        assert s.game_detail(g['id'])['attempts'][0]['moves']==before['moves']
        assert s.snapshot(tid)['complete_pairs']==1
        assert s.one('SELECT count(*) n FROM rc_games')['n']==2
        s.log(aid,['late diagnostic'])
        assert read(s.db,aid)[0]['line']=='late diagnostic'
        assert read(s.db,aid,100,False)[-1]['line']=='late diagnostic'
        assert s.one('SELECT min(id) n FROM log_blocks')['n']>max(row[0] for row in raw_logs)
        other=create(s,'classic','Classic')
        k=play(s,other)
        assert not ga.find(s.db,k['aid'])
        assert len(list(ga.all_moves(s.db,k['aid'])))==7


@pytest.mark.parametrize('empty',[False,True])
def test_lost_main_file_recovers_verifiable_history_instead_of_starting_blank(tmp_path,empty):
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        g=play(s,tid)
        s.set_state(tid,'paused')
        s.backup()
    db=tmp_path/'arena.sqlite3'
    if empty:
        db.write_bytes(b'')
    else:
        db.unlink()
    with closing(Store(tmp_path)) as s:
        assert s.warning and s.snapshot(tid)['official_games']==1
        assert len(s.game_detail(g['id'])['attempts'][0]['moves'])==7


def test_no_database_or_recovery_never_appears_as_empty_workspace(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        play(s,tid)
    (tmp_path/'arena.sqlite3').unlink()
    record=next((tmp_path/'records').glob('*.eag'))
    before=record.read_bytes()
    with pytest.raises(SavingError,match='missing'):
        Store(tmp_path)
    assert record.read_bytes()==before
    assert not (tmp_path/'arena.sqlite3').exists()


def test_explicit_lean_does_not_discard_failures_or_diagnostics(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s,'lean')
        a=play(s,tid);b=play(s,tid,'timeout','0-1')
        ar=ga.find(s.db,a['aid']);br=ga.find(s.db,b['aid'])
        assert ar.omitted==21 and br.omitted==0
        assert ar.plies==br.plies==7
        assert '< bestmove h5f7' in [l[1] for l in ar.logs()]
        assert 'stderr note' in [l[1] for l in ar.logs()]
        assert s.game_detail(a['id'])['attempts'][0]['diagnostic_lines_omitted']==21
        s.set_state(tid,'paused')
        s.requeue(tid,[a['id']],mode='diagnostic')
        s.set_state(tid,'running')
        retry=s.claim(tid,a['id'])
        s.log(retry['aid'],['< info depth 100 score cp 7'])
        s.finish(retry['aid'],'1-0','checkmate')
        assert ga.find(s.db,retry['aid']).lines==1
        assert s.one('SELECT official FROM games WHERE id=?',(a['id'],))['official']==a['aid']


@pytest.mark.parametrize('failure',['wal','fsync','sql'])
def test_failure_on_seal_keeps_live_data_and_official_result_atomic(tmp_path,failure):
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        original=play(s,tid);g=begin(s,tid)
        raw=read(s.db,g['aid'])
        s.backup()
        rec=record_from(s.backup_file,original['aid'])
        if failure=='wal':
            s.db.execute("CREATE TRIGGER broken BEFORE INSERT ON outbox BEGIN SELECT RAISE(ABORT,'disk full');END")
        if failure=='sql':
            s.db.execute("CREATE TRIGGER broken BEFORE INSERT ON game_records BEGIN SELECT RAISE(ABORT,'disk full');END")
        with pytest.raises(SavingError):
            if failure=='fsync':
                with patch('os.fsync',side_effect=OSError('disk full')):
                    s.finish(g['aid'],'1-0','checkmate')
            else:s.finish(g['aid'],'1-0','checkmate')
        assert rec.pgn()==s.pgn(original['aid'])
        assert s.one('SELECT ended FROM attempts WHERE id=?',(g['aid'],))['ended'] is None
        assert s.snapshot(tid)['official_games']==1
        assert read(s.db,g['aid'])==raw
        assert not ga.find(s.db,g['aid'])
        assert len(list(ga.move_source(s.db,g['aid'])))==7
        s.db.execute('DROP TRIGGER IF EXISTS broken')
        s.failure=''
        s.finish(g['aid'],'1-0','checkmate')
        assert s.snapshot(tid)['official_games']==2
        assert read(s.db,g['aid'])==raw


def test_rotation_independent_prefixes_and_missing_current_backup(tmp_path):
    with closing(Store(tmp_path)) as s:
        s.save_storage_settings({'backup_copies':2,'backup_minutes':3})
        tid=create(s)
        a=play(s,tid);s.backup()
        old=s.backup_file;ra=record_from(old,a['aid'])
        b=play(s,tid);s.backup()
        assert record_from(old,b['aid']) is None
        assert ra.pgn()==s.pgn(a['aid'])
        rb=record_from(s.backup_file,b['aid'])
        assert rb.pgn()==s.pgn(b['aid'])
        assert rb.path!=ra.path!=ga.find(s.db,a['aid']).path
        s.backup()
        assert s.backup_state['history_copied_bytes']>0
        s.backup()
        assert s.backup_state['history_copied_bytes']==0
        assert s.backup_state['history_reused_bytes']==inventory(s)['archive_bytes']
        assert not s.backup(force=False)
        record_from(s.backup_file,a['aid']).path.unlink()
        assert s.backup(force=False)
        assert record_from(s.backup_file,a['aid']).pgn()==s.pgn(a['aid'])
        assert inventory(s)['archive']['plies']==14


def test_repair_missing_original_and_reject_undetectable_loss(tmp_path):
    s=Store(tmp_path);tid=create(s);g=play(s,tid);s.set_state(tid,'paused');s.backup()
    file=ga.find(s.db,g['aid']).path;ref=file.read_bytes()
    s.close()
    file.write_bytes(ref[:-3]+b'bad')
    with closing(Store(tmp_path)) as s:
        assert 'Repaired' in s.warning
        assert file.read_bytes()==ref
        assert list(file.parent.glob('*.damaged-*'))
        assert s.snapshot(tid)['official_games']==1
    file.unlink()
    for candidate in snapshots(tmp_path):
        record=record_from(candidate,g['aid'])
        if record:record.path.unlink()
    with pytest.raises(SavingError,match='Missing or damaged'):
        Store(tmp_path)
    file.write_bytes(ref)
    with closing(Store(tmp_path)) as recovered:
        assert recovered.snapshot(tid)['official_games']==1


def test_corrupt_primary_database_and_missing_pack_recover_together(tmp_path):
    s=Store(tmp_path);tid=create(s)
    g=play(s,tid);s.set_state(tid,'paused');s.backup()
    path=ga.find(s.db,g['aid']).path
    original=s.pgn(g['aid'])
    s.close()
    (tmp_path/'arena.sqlite3').write_bytes(b'broken database')
    path.unlink()
    with closing(Store(tmp_path)) as restored:
        assert restored.pgn(g['aid'])==original
        assert 'Restored verified backup' in restored.warning
        assert path.is_file()


def test_interrupted_replacement_preserves_original_pair(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        one=play(s,tid);play(s,tid)
        s.set_state(tid,'paused');s.backup()
        first=s.games(tid)['items'][0]
        s.requeue(tid,[one['id']],mode='replacement')
        s.set_state(tid,'running')
        g=s.claim(tid,one['id']);s.finish(g['aid'],'*','interrupted')
        assert s.games(tid)['items'][0]['official']==first['official']
        assert s.snapshot(tid)['complete_pairs']==1


def test_deletion_drops_only_its_own_records_and_mirrors(tmp_path):
    with closing(Store(tmp_path)) as s:
        a=create(s);ga1=play(s,a);s.set_state(a,'paused')
        b=create(s,'archive','B');gb=play(s,b);s.set_state(b,'paused')
        for _ in range(3):s.backup()
        victim=ga.find(s.db,ga1['aid'])
        other=ga.find(s.db,gb['aid'])
        unknown=victim.path.parent/'other.eag';unknown.write_bytes(b'data')
        s.delete_tournament(a,'Archive games')
        assert not victim.path.exists() and unknown.read_bytes()==b'data'
        assert other.pgn()==s.pgn(gb['aid'])
        assert not list(tmp_path.rglob(a+'-*.eag'))
        assert (tmp_path/'games.pgn').read_bytes()==other.pgn().encode()
        for backup in snapshots(tmp_path):
            assert record_from(backup,ga1['aid']) is None
            assert record_from(backup,gb['aid']).pgn()==other.pgn()
        s.optimize_storage()
        assert not victim.path.exists() and unknown.exists()
        assert inventory(s)['archive']['attempts']==1


def test_unmodified_older_worker_cannot_ignore_archived_moves(tmp_path):
    s=Store(tmp_path);tid=create(s);play(s,tid);s.close()
    with closing(sqlite3.connect(tmp_path/'arena.sqlite3')) as legacy:
        assert legacy.execute('pragma integrity_check').fetchone()[0]=='ok'
        with pytest.raises(sqlite3.OperationalError,match='engine_arena_game_archive_v1'):
            legacy.execute("INSERT OR IGNORE INTO workspace_version VALUES(1,'refuse',0)")


def test_codec_resists_truncation_corruption_gaps_and_reversed_reads():
    original=[(i*3,'line '+str(i)+' ♟'+'A'*150,123456.789+i/1700) for i in range(14503)]
    for zstd in (None,record_codec.zstd):
        with patch.object(record_codec,'zstd',zstd):
            raw=b''.join(record_codec.log_frames(original))
            assert list(record_codec.log_rows(io.BytesIO(raw),0,len(raw)))==original
            assert list(record_codec.log_rows(io.BytesIO(raw),0,len(raw),True))==original[::-1]
            for corrupt in (raw[:-1],raw[:8]+b'\xff'*8+raw[16:],raw[:38]+bytes([raw[38]^0xfa])+raw[39:]):
                with pytest.raises(record_codec.BadRecord):
                    list(record_codec.log_rows(io.BytesIO(corrupt),0,len(corrupt)))
