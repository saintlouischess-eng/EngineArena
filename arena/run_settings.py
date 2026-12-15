"""Small, transactionally consistent settings for the live path.

The opening inventory is part of the recorded conditions. It can be many MB.
The scheduler needs one position, and most readers need none. The authoritative
setup and standalone exports keep their original representation.
"""
from __future__ import annotations

from collections import OrderedDict
import json
import sqlite3

# Limit decoded opening pools on the single writer. Game tasks and admission
# cursors never retain a reference to the catalogue. Large books may use one slot.
POOL_BYTES = 12 * 1024 * 1024
MAX_POOLS = 4


def initialize(store):
    db = store.db
    db.execute('''CREATE TABLE IF NOT EXISTS run_settings(
      tid TEXT PRIMARY KEY, body TEXT NOT NULL, opening_count INTEGER NOT NULL,
      generation BLOB NOT NULL) WITHOUT ROWID''')
    # SQLite executes these synchronously inside the setup transaction, including
    # raw updates from an older executable that doesn't know about this cache.
    for op, action in (('insert', 'INSERT'), ('update', 'UPDATE OF settings')):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS run_settings_{op} AFTER {action} ON tournaments
          BEGIN
            INSERT INTO run_settings VALUES(
              NEW.id, json_remove(NEW.settings,'$.openings','$._opening_catalog'),
              coalesce(json_array_length(NEW.settings,'$.openings'),json_extract(NEW.settings,'$._opening_catalog.count'),0),randomblob(16))
            ON CONFLICT(tid) DO UPDATE SET body=excluded.body,
              opening_count=excluded.opening_count,generation=excluded.generation;
          END''')
    db.execute('''CREATE TRIGGER IF NOT EXISTS run_settings_delete AFTER DELETE ON tournaments
                  BEGIN DELETE FROM run_settings WHERE tid=OLD.id; END''')
    db.execute('''INSERT INTO run_settings
        SELECT id,json_remove(settings,'$.openings','$._opening_catalog'),
               coalesce(json_array_length(settings,'$.openings'),json_extract(settings,'$._opening_catalog.count'),0),randomblob(16)
          FROM tournaments t WHERE NOT EXISTS (SELECT 1 FROM run_settings s WHERE s.tid=t.id)''')


def present(db):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='run_settings'").fetchone() is not None


def settings_row(db, tid):
    """Return name and condition JSON without the starting position array.

    Reports and the Player Arena exporter may have opened older/minimal databases.
    """
    if present(db):
        row = db.execute('''SELECT t.name,r.body settings FROM tournaments t
                            JOIN run_settings r ON r.tid=t.id WHERE t.id=?''', (tid,)).fetchone()
        if row is not None:
            return row
    # Small read-only broadcast fixtures and early workspaces can expose
    # only the ID and settings columns.
    if not any(r[1]=='name' for r in db.execute('PRAGMA table_info(tournaments)')):
        return db.execute("SELECT '' AS name,settings FROM tournaments WHERE id=?",(tid,)).fetchone()
    return db.execute('SELECT name,settings FROM tournaments WHERE id=?', (tid,)).fetchone()


def tournament(store, tid):
    # Read all live state in the same statement. A caller may customise its own
    # settings dictionary; nothing here is shared across game coroutines.
    try:
        row = store.one('''SELECT t.id,t.name,t.state,t.created,t.total,t.cursor,t.round,
            t.dependency,t.note,t.started_once,t.setup_revision,
            r.body settings,r.opening_count
            FROM tournaments t JOIN run_settings r ON r.tid=t.id WHERE t.id=?''', (tid,))
    except sqlite3.OperationalError as exc:
        if 'no such table: run_settings' not in str(exc):
            raise
        row = None
    if row is None:
        row = store.tournament(tid)
        row['opening_count'] = len(row['settings'].pop('openings', ()))
        return row
    return store._describe_tournament(row)


def openings(store, tid):
    """Only called when materialising a new pair, inside its transaction."""
    row = store.db.execute('SELECT generation FROM run_settings WHERE tid=?', (tid,)).fetchone()
    if not row:
        raise ValueError('Tournament opening inventory not found')
    pools = getattr(store, '_opening_pools', None)
    if pools is None:
        pools = store._opening_pools = OrderedDict()
    generation = bytes(row[0])
    if tid in pools and pools[tid][0] == generation:
        pools.move_to_end(tid)
        return pools[tid][2]
    raw = store.db.execute('SELECT settings FROM tournaments WHERE id=?', (tid,)).fetchone()[0]
    from .opening_catalog import MARKER, PageList
    settings=json.loads(raw)
    items = PageList(store.db,tid,settings[MARKER]) if MARKER in settings else settings['openings']
    weight = len(raw.encode('utf-8'))
    pools.pop(tid, None)
    while pools and (len(pools) >= MAX_POOLS or sum(r[1] for r in pools.values()) + weight > POOL_BYTES):
        pools.popitem(last=False)
    pools[tid] = (generation, weight, items)
    return items

