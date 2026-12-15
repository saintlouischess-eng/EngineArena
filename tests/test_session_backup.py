"""Opening a giant event to look at a board does not copy every game."""
from contextlib import closing
import hashlib
import json
import sqlite3
import threading
from unittest.mock import patch

import pytest

from arena import activity,session_backup,copy_service
from arena.store import Store
from arena.record_codec import BadRecord
from test_game_archive import create,play


def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def games(s):
    tid=create(s)
    g=play(s,tid)
    s.set_state(tid,'paused')
    assert s.backup(force=False)
    return tid,g


def idle(s):
    activity.observe(s)
    s.save_display(json.dumps(dict(theme='dark',fontSize=20)))
    old=s.setup_draft()
    s.setup_draft(dict(value={'version':1,'fields':{'tname':'One million'}},revision=old['revision']))
    activity.close(s)


def test_complete_session_update_and_recovery_after_losing_main_database(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid,g=games(s)
        prior=s.backup_file
        key=s.one('SELECT revision FROM workspace_version')['revision']
        files=[prior,*prior.with_suffix('.records').glob('*.eag')]
        before={p:(p.stat().st_mtime_ns,digest(p)) for p in files}
        idle(s)
        assert key==s.one('SELECT revision FROM workspace_version')['revision']
        with patch.object(s,'_backup_snapshot',side_effect=AssertionError('Unexpected complete copy')):
            assert s.backup(force=False)
            assert s.backup_state['session_only']
            assert not s.backup(force=False)
        assert s.backup_state['session_bytes']<4096
        assert before=={p:(p.stat().st_mtime_ns,digest(p)) for p in files}
        assert session_backup.side(prior).is_file()
        assert copy_service.verify_folder(tmp_path,lambda **_:None,threading.Event())['verified_databases']==2
    with closing(Store(tmp_path)) as s:
        assert not s.backup(force=False)
        assert s.backup_file==prior
    (tmp_path/'arena.sqlite3').unlink()
    with closing(Store(tmp_path)) as s:
        assert 'settings restored' in s.warning
        assert activity.report(s,tid)['total']==1
        assert activity.report(s)['items'][0]['outcome']=='closed normally'
        assert s.snapshot(tid)['official_games']==1
        assert s.game_detail(g['id'])['attempts'][0]['moves'][-1]['san']=='Qxf7#'
        assert s.setup_draft()['value']['fields']['tname']=='One million'
        assert json.loads(s.one("select body from preferences where name='ui'")['body'])['fontSize']==20
        assert s.one('SELECT count(*) n FROM rc_games')['n']==1


def test_damage_to_activity_does_not_lose_verified_results(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid,g=games(s);idle(s);s.backup(False)
        file=session_backup.side(s.backup_file)
        file.write_bytes(file.read_bytes()[:-4])
        with pytest.raises(BadRecord):copy_service.verify_folder(tmp_path,lambda **_:None,threading.Event())
    (tmp_path/'arena.sqlite3').write_bytes(b'broken')
    with closing(Store(tmp_path)) as s:
        assert 'could not be restored' in s.warning
        assert s.snapshot(tid)['official_games']==1
        assert s.one("SELECT count(*) n FROM rc_games")['n']==1
        assert s.one("SELECT body FROM preferences WHERE name='ui'") is None


def test_no_shortcut_for_any_data_or_configuration_write(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid,g=games(s);first=s.backup_file
        for _ in range(3):
            idle(s)
            assert s.backup(False) and s.backup_state['session_only']
            assert s.backup_file==first
        s.set_concurrency(tid,3)
        idle(s)
        assert s.backup(False) and not s.backup_state['session_only']
        assert s.backup_file!=first
        s.execute("INSERT OR REPLACE INTO preferences VALUES('engine-setting','42')",report_change=False)
        assert s.backup(False) and not s.backup_state['session_only']
        assert not s.backup(False)
        assert s.backup(force=True) and not s.backup_state['session_only']
        assert s.backup_file==first and not session_backup.side(first).exists()
        with closing(sqlite3.connect(first)) as db:
            assert db.execute("SELECT body FROM preferences WHERE name='engine-setting'").fetchone()[0]=='42'


def test_new_generation_does_not_adopt_previous_preferences(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid,g=games(s);idle(s);s.backup(False)
        old=session_backup.side(s.backup_file).read_bytes()
        s.save_display('{"theme":"light"}')
        assert s.backup()
        latest=s.backup_file
        session_backup.side(latest).write_bytes(old)
    (tmp_path/'arena.sqlite3').unlink()
    with closing(Store(tmp_path)) as s:
        assert s.snapshot(tid)['official_games']==1
        assert json.loads(s.one("SELECT body FROM preferences WHERE name='ui'")['body'])['theme']=='light'


def test_missing_update_is_rebuilt_when_backup_is_otherwise_current(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid,g=games(s);idle(s);s.backup(False)
        file=session_backup.side(s.backup_file)
        file.unlink()
        assert s.backup(False) and s.backup_state['session_only']
        assert file.is_file()


def test_interrupted_supplement_and_oversized_pref_fall_back_to_full_image(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid,g=games(s);idle(s)
        with patch.object(session_backup,'_write',side_effect=OSError('injected')):
            assert s.backup(False)
            assert not s.backup_state['session_only']
        idle(s)
        with patch.object(session_backup,'MAX_LINE',8):
            assert s.backup(False)
            assert not s.backup_state['session_only']


def test_backup_session_race_requires_full_snapshot_for_new_game(tmp_path):
    entered=threading.Event();proceed=threading.Event();errors=[]
    with closing(Store(tmp_path)) as s:
        tid,g=games(s);idle(s)
        old=session_backup._write
        def slow(*args):
            entered.set();assert proceed.wait(10)
            return old(*args)
        def backup():
            try:s.backup(False)
            except Exception as e:errors.append(e)
        with patch.object(session_backup,'_write',slow):
            t=threading.Thread(target=backup)
            try:
                t.start();assert entered.wait(10)
                s.set_state(tid,'running');play(s,tid);s.set_state(tid,'paused')
            finally:
                proceed.set();t.join(20)
        assert not t.is_alive() and not errors
        assert s.backup_revision<s.data_revision
        assert s.backup(False)
        assert not s.backup_state['session_only']
        with closing(sqlite3.connect(s.backup_file)) as db:
            assert db.execute('select count(*) from game_records').fetchone()[0]==2


def test_deleted_tournament_cannot_remain_in_recent_activity(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid,g=games(s);idle(s);s.backup(False)
        first=s.backup_file;side=session_backup.side(first)
        assert side.exists()
        s.delete_tournament(tid,'Archive games')
        assert not side.exists()
        with closing(sqlite3.connect(first)) as db:
            assert not db.execute("select 1 from activity_spans where tid=?",(tid,)).fetchone()
            assert db.execute("select body from preferences where name='ui'").fetchone()
