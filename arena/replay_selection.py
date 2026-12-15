"""Bounded SQL selections for replay and dependency invalidation."""
from contextlib import contextmanager
import json
from .history import issues
from .models import FAILURES


class Selection:
    """A repeatable, stable set while official results or dependencies change."""
    def __init__(self,db):
        self.db=db

    def __bool__(self):
        return self.db.execute('SELECT 1 FROM replay_rows LIMIT 1').fetchone() is not None

    def __iter__(self):
        return iter(self.db.execute('''SELECT g.round,g.a,g.b,g.pair_no FROM replay_rows r
                                       CROSS JOIN games g ON g.rowid=r.rid'''))

    def queue(self,mode):
        return self.db.execute("""UPDATE games SET state='pending',mode=? WHERE invalid=0
                  AND rowid IN (SELECT rid FROM replay_rows)""",(mode,)).rowcount


@contextmanager
def selected(store,t,ids,reason):
    """Never retain opening JSON for the entire replay selection in RAM."""
    db,tid=store.db,t['id']
    if not ids and not reason:
        raise ValueError('Select games or a failure filter')
    # TEMP uses SQLite's bounded pager and can spill to disk.
    # Clear the selection even when presenting a dependency confirmation.
    db.execute('CREATE TEMP TABLE IF NOT EXISTS replay_rows(rid INTEGER PRIMARY KEY)')
    db.execute('CREATE TEMP TABLE IF NOT EXISTS selected_games(id TEXT PRIMARY KEY) WITHOUT ROWID')
    db.execute('SAVEPOINT select_replays')
    try:
        db.execute('DELETE FROM replay_rows')
        db.execute('DELETE FROM selected_games')
        if ids:
            db.executemany('INSERT OR IGNORE INTO selected_games VALUES(?)',((i,) for i in ids))
            sql='''SELECT g.rowid FROM selected_games s CROSS JOIN games g ON g.id=s.id
                   WHERE g.tid=? AND g.invalid=0'''
            args=[tid]
        elif reason=='failed' or reason in FAILURES:
            source,args=issues(reason,tid)
            sql='SELECT g.rowid FROM ('+source+') h CROSS JOIN games g ON g.rowid=h.rid WHERE g.invalid=0'
        else:
            sql='''SELECT g.rowid FROM games g JOIN attempts a ON a.id=g.official
                   WHERE g.tid=? AND g.invalid=0 AND a.reason=?'''
            args=[tid,reason]
        active=t['settings'].get('rr_active_slots')
        if active is not None:
            sql+=' AND g.white IN (SELECT value FROM json_each(?)) AND g.black IN (SELECT value FROM json_each(?))'
            args.extend([json.dumps(active)]*2)
        db.execute('INSERT OR IGNORE INTO replay_rows '+sql,args)
        db.execute('RELEASE select_replays')
    except BaseException:
        if db.in_transaction:
            db.execute('ROLLBACK TO select_replays')
            db.execute('RELEASE select_replays')
        raise
    try:
        yield Selection(db)
    finally:
        db.execute('DELETE FROM replay_rows')
        db.execute('DELETE FROM selected_games')


def affected_games(store,tid,predicate,args):
    """Iterate an immutable list of row IDs, even as games change state."""
    db=store.db
    if not db.in_transaction:
        raise RuntimeError('Dependency changes require a transaction')
    db.execute('CREATE TEMP TABLE IF NOT EXISTS dependent_rows(rid INTEGER PRIMARY KEY)')
    db.execute('DELETE FROM dependent_rows')
    db.execute('INSERT INTO dependent_rows SELECT rowid FROM games WHERE tid=? AND invalid=0 AND '+predicate,
               (tid,*args))
    for rid, in db.execute('SELECT rid FROM dependent_rows ORDER BY rid'):
        yield store.one('SELECT * FROM games WHERE rowid=?',(rid,))
    db.execute('DELETE FROM dependent_rows')
