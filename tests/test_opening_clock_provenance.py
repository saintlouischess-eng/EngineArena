from contextlib import closing
import json
import sqlite3

from arena.pgn_format import render_attempt
from arena.store import Store
from test_core import profile


def test_old_started_event_preserves_clock_and_unstarted_event_upgrades(tmp_path):
    settings = {"time_control": {"kind": "staged", "stages": [{"moves": 40, "seconds": 491}], "repeat": True}}
    with closing(Store(tmp_path)) as store:
        ids = [store.create_tournament(name, [profile("A"), profile("B")], settings, backup=False)["id"]
               for name in ("started", "unstarted")]
        assert all(store.tournament(tid)["settings"]["staged_opening_moves"] for tid in ids)
        store.set_state(ids[0], "running")
        store.set_state(ids[0], "paused")
        path = store.path
    # Recreate what a pre-fix database contained before it was opened by the new worker.
    with closing(sqlite3.connect(path)) as old, old:
        old.execute("UPDATE tournaments SET settings=json_remove(settings,'$.staged_opening_moves')")
        old.execute("DELETE FROM preferences WHERE name='staged_opening_moves_v1'")
    with closing(Store(tmp_path)) as store:
        assert "staged_opening_moves" not in store.tournament(ids[0])["settings"]
        assert store.tournament(ids[1])["settings"]["staged_opening_moves"] is True
        for tid, expected in zip(ids, ("Start stages at opening exit", "Count recorded opening moves")):
            store.set_state(tid, "running")
            store.fill_queue(tid, 2)
            game = store.claim(tid)
            store.finish(game["aid"], "1/2-1/2", "fixture")
            pgn = render_attempt(store.db, game["aid"])
            assert f'[OpeningClockRule "{expected}"]' in pgn
            cond = store.one("SELECT c.body FROM rc_games g JOIN rc_conditions c ON c.id=g.conditions WHERE g.gid=?", (game["id"],))
            assert bool(json.loads(cond["body"]).get("staged_opening_moves")) == (tid == ids[1])
            store.set_state(tid, "paused")
