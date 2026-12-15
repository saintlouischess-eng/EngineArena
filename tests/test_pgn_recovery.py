"""PGN recovery at scale is atomic across interrupted restarts."""
from contextlib import closing
from unittest.mock import patch

import pytest

from arena.store import Store, SavingError
from test_game_archive import create


def saved(path, mode, *, backlog=False):
    with closing(Store(path)) as s:
        tid=create(s,mode,cycles=73)
        for _ in range(146):
            s.fill_queue(tid,16)
            game=s.claim(tid)
            s.finish(game['aid'],'1/2-1/2','fixture')
        s.set_state(tid,'paused')
        if not backlog:
            for _ in range(3):s.export_pending()
        games=path/'games.pgn'
        if not backlog:
            assert games.read_bytes().count(b'[GameId ') == 146
        return tid,games.read_bytes()


@pytest.mark.parametrize('mode',['archive','classic'])
@pytest.mark.parametrize('missing',[False,True])
def test_rebuild_does_not_stop_at_64_and_survives_repeated_restart(tmp_path,mode,missing):
    tid,expected=saved(tmp_path,mode)
    path=tmp_path/'games.pgn'
    if missing:path.unlink()
    else:path.write_bytes(expected[:912])
    with closing(Store(tmp_path,defer_maintenance=True)) as s:
        assert s.startup_pending
        assert s.maintenance_state['busy']
        s.finish_startup()
        assert not s.startup_pending
        assert not s.maintenance_state['busy']
        assert s.snapshot(tid)['official_games']==146
        assert path.read_bytes()==expected
    with closing(Store(tmp_path,defer_maintenance=True)) as s:
        assert not s.startup_pending
        s.export_pending()
        assert path.read_bytes()==expected
        assert s.one("SELECT offset FROM exports WHERE stream='games'")['offset']==len(expected)


def test_large_outbox_after_crash_publishes_every_attempt(tmp_path):
    tid,empty=saved(tmp_path,'archive',backlog=True)
    assert not empty
    with closing(Store(tmp_path)) as s:
        assert s.snapshot(tid)['official_games']==146
        assert (tmp_path/'games.pgn').read_bytes().count(b'[GameId ') == 146


def test_interrupted_repair_retries_and_never_truncates_the_remaining_file(tmp_path):
    tid,expected=saved(tmp_path,'archive')
    path=tmp_path/'games.pgn'
    saved_prefix=expected[:2304]
    path.write_bytes(saved_prefix)
    with closing(Store(tmp_path,defer_maintenance=True)) as s:
        with patch('arena.deletion.os.replace',side_effect=OSError('file locked')):
            with pytest.raises(SavingError,match='file locked'):s.finish_startup()
        assert path.read_bytes()==saved_prefix
        assert s.one('SELECT 1 FROM pgn_rebuild')
    with closing(Store(tmp_path)) as s:
        assert path.read_bytes()==expected
        assert not s.one('SELECT 1 FROM pgn_rebuild')
        assert not (tmp_path/'games.pgn.rebuild').exists()
        assert s.snapshot(tid)['official_games']==146
        path.write_bytes(saved_prefix)
        s.export_pending()
        assert path.read_bytes()==expected
