import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest

from arena.clean_shutdown import CHECK_INTERVAL
from arena.store import Store


def aged_workspace(folder, *, with_logs=False):
    with closing(Store(folder)) as store:
        store.execute("INSERT INTO preferences VALUES ('launch_fixture', 'preserved')")
        if with_logs:
            # Enough rows to exercise SQLite's progress handler during quick_check.
            store.execute("""
                WITH RECURSIVE n(i) AS (
                    VALUES(1) UNION ALL SELECT i + 1 FROM n WHERE i < 40000
                )
                INSERT INTO logs(aid,line,created) SELECT 'fixture','info',i FROM n
            """)
        store.backup()
        store.checked_at = time.time() - 2 * CHECK_INTERVAL
        return store.checked_at


def watch_quick_check(folder, monkeypatch):
    statements = []
    connect = sqlite3.connect

    def observe(sql):
        if 'quick_check' in sql.lower():
            statements.append(sql)

    def traced(database, *args, **kwargs):
        connection = connect(database, *args, **kwargs)
        if Path(database) == folder / 'arena.sqlite3':
            connection.set_trace_callback(observe)
        return connection

    monkeypatch.setattr(sqlite3, 'connect', traced)
    return statements


def test_defer_before_scan_preserves_due_date_and_next_check_runs(tmp_path, monkeypatch):
    checked = aged_workspace(tmp_path)
    scans = watch_quick_check(tmp_path, monkeypatch)
    with closing(Store(tmp_path, defer_periodic_check=lambda: True)) as store:
        assert not scans
        assert store.checked_at == checked
        assert store.one("SELECT body FROM preferences WHERE name='launch_fixture'") == {'body': 'preserved'}

    receipt = json.loads((tmp_path / 'clean-shutdown.json').read_text())
    assert receipt['checked_at'] == checked
    with closing(Store(tmp_path)) as store:
        assert scans
        assert store.checked_at > checked


def test_defer_during_real_scan_preserves_live_store(tmp_path, monkeypatch):
    checked = aged_workspace(tmp_path, with_logs=True)
    scans = watch_quick_check(tmp_path, monkeypatch)
    with closing(Store(tmp_path, defer_periodic_check=lambda: bool(scans))) as store:
        assert scans
        assert store.checked_at == checked
        assert not store.warning
        assert not list(tmp_path.glob('*.damaged-*'))
        # A leaked progress handler would interrupt this query or subsequent writes.
        assert store.one("SELECT sum(created) AS total FROM logs")['total'] == 40000 * 40001 / 2
        store.execute("UPDATE preferences SET body='updated' WHERE name='launch_fixture'")
        assert store.one("SELECT body FROM preferences WHERE name='launch_fixture'") == {'body': 'updated'}


@pytest.mark.parametrize('receipt_state', ['missing', 'mismatch', 'future', 'never_checked'])
def test_defer_cannot_bypass_mandatory_check(tmp_path, monkeypatch, receipt_state):
    aged_workspace(tmp_path)
    path = tmp_path / 'clean-shutdown.json'
    receipt = json.loads(path.read_text())
    if receipt_state == 'missing':
        path.unlink()
    else:
        if receipt_state == 'mismatch':
            receipt['database'][0][1] -= 1
        elif receipt_state == 'future':
            receipt['checked_at'] = time.time() + CHECK_INTERVAL
        else:
            receipt['checked_at'] = 0
        path.write_text(json.dumps(receipt))

    scans = watch_quick_check(tmp_path, monkeypatch)
    with closing(Store(tmp_path, defer_periodic_check=lambda: True)) as store:
        assert scans
        assert time.time() - CHECK_INTERVAL < store.checked_at <= time.time()


def test_defer_request_still_recovers_genuinely_damaged_primary(tmp_path):
    aged_workspace(tmp_path)
    with (tmp_path / 'arena.sqlite3').open('r+b') as damaged:
        damaged.write(b'damaged header!!')
    with closing(Store(tmp_path, defer_periodic_check=lambda: True)) as store:
        assert 'Restored verified backup' in store.warning
        assert list(tmp_path.glob('arena.sqlite3.damaged-*'))
        assert store.one("SELECT body FROM preferences WHERE name='launch_fixture'") == {'body': 'preserved'}
