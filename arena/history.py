"""Small transactional counters and indexed history for long tournaments."""
import json
from functools import lru_cache
from pathlib import Path
import sqlite3

from .models import FAILURES


_ISSUES = ','.join("'" + r + "'" for r in FAILURES)


def initialize(store):
    # An unexpected restart or a visit to the failure tab should cost in
    # proportion to the interrupted/failed attempts, not every completed game.
    store.db.execute('CREATE INDEX IF NOT EXISTS attempts_unfinished ON attempts(gid,id) WHERE ended IS NULL')
    store.db.execute(f'CREATE INDEX IF NOT EXISTS attempts_issues ON attempts(reason,gid,id) WHERE reason IN ({_ISSUES})')
    if store.one("SELECT name FROM sqlite_master WHERE type='table' AND name='game_counts'"):
        return
    # Table, backfill and triggers commit together, including on older databases.
    with store.tx():
        store.db.execute('''CREATE TABLE game_counts(tid TEXT,state TEXT,invalid INTEGER,
            has_official INTEGER,n INTEGER NOT NULL CHECK(n>=0),
            PRIMARY KEY(tid,state,invalid,has_official))''')
        store.db.execute('''INSERT INTO game_counts SELECT tid,state,invalid,official IS NOT NULL,count(*)
            FROM games GROUP BY tid,state,invalid,official IS NOT NULL''')
        store.db.execute('''CREATE TRIGGER game_counts_insert AFTER INSERT ON games BEGIN
            INSERT INTO game_counts VALUES(new.tid,new.state,new.invalid,new.official IS NOT NULL,1)
            ON CONFLICT(tid,state,invalid,has_official) DO UPDATE SET n=n+1;
            END''')
        store.db.execute('''CREATE TRIGGER game_counts_delete AFTER DELETE ON games BEGIN
            UPDATE game_counts SET n=n-1 WHERE tid=old.tid AND state=old.state AND invalid=old.invalid
                AND has_official=(old.official IS NOT NULL);
            END''')
        store.db.execute('''CREATE TRIGGER game_counts_update AFTER UPDATE OF tid,state,invalid,official ON games BEGIN
            UPDATE game_counts SET n=n-1 WHERE tid=old.tid AND state=old.state AND invalid=old.invalid
                AND has_official=(old.official IS NOT NULL);
            INSERT INTO game_counts VALUES(new.tid,new.state,new.invalid,new.official IS NOT NULL,1)
            ON CONFLICT(tid,state,invalid,has_official) DO UPDATE SET n=n+1;
            END''')


def issues(reason,tid):
    """An interruption stays discoverable even after a successful retry.

    Other reasons count only when official. Start at the selective partial
    index. Looking up a game for each exception avoids two scans of all games.
    """
    sql=f'''SELECT DISTINCT g.rowid rid,g.number
            FROM attempts x CROSS JOIN games g ON g.id=x.gid
            WHERE x.reason IN ({_ISSUES}) AND g.tid=?'''
    args=[tid]
    if reason=='failed':
        sql+=" AND (x.reason='interrupted' OR x.id=g.official)"
    elif reason=='interrupted':
        sql+=" AND x.reason='interrupted'"
    else:
        sql+=' AND x.reason=? AND x.id=g.official'
        args.append(reason)
    return sql,args


def page_ids(db,tid,reason,offset,limit):
    if reason=='failed' or reason in FAILURES:
        source,args=issues(reason,tid)
        total=db.execute('SELECT count(*) FROM ('+source+')',args).fetchone()[0]
    elif reason in ('','pending','running','completed','invalidated'):
        predicate=' AND state=?' if reason else ''
        args=[tid,reason] if reason else [tid]
        total=db.execute('SELECT coalesce(sum(n),0) FROM game_counts WHERE tid=?'+predicate,args).fetchone()[0]
        source='SELECT rowid rid,number FROM games WHERE tid=?'+predicate
    else:
        # Preserve custom result reasons and historical states for API callers.
        source='''SELECT g.rowid rid,g.number FROM games g LEFT JOIN attempts a
                  ON a.id=g.official WHERE g.tid=? AND (a.reason=? OR g.state=?)'''
        args=[tid,reason,reason]
        total=db.execute('SELECT count(*) FROM ('+source+')',args).fetchone()[0]
    count=max(0,min(total-offset,limit))
    skip=max(0,total-offset-count)
    reverse=skip<offset
    order=' DESC' if reverse else ' ASC'
    query=source+' ORDER BY number'+order+' LIMIT ? OFFSET ?'
    return total,query,[*args,count,skip if reverse else offset]


def game_page(db,tid,reason='',offset=0,limit=100):
    if offset<0 or limit<1:raise ValueError('Invalid game-history page')
    @lru_cache(maxsize=256)
    def participant(tid,slot):return json.loads(db.execute('SELECT profile FROM participants WHERE tid=? AND slot=?',(tid,slot)).fetchone()[0])
    total,query,args=page_ids(db,tid,reason,offset,limit)
    items=[dict(r) for r in db.execute('''SELECT g.*,a.result,a.reason,
        (SELECT count(*) FROM attempts x WHERE x.gid=g.id) attempts,
        (SELECT clocks FROM attempts x WHERE x.gid=g.id ORDER BY seq DESC LIMIT 1) last_clocks
        FROM ('''+query+''') h JOIN games g ON g.rowid=h.rid
        LEFT JOIN attempts a ON a.id=g.official ORDER BY g.number''',args)]
    from .openings import tournament_clocks
    from .run_settings import settings_row
    tournament=settings_row(db,tid)
    if not tournament:raise ValueError('Tournament no longer exists')
    settings=json.loads(tournament[1])
    from .knockout import game_label
    for g in items:
        profiles={side:participant(tid,g[side]) for side in ('white','black')}
        g['white_name']=profiles['white']['name'];g['black_name']=profiles['black']['name']
        last_clocks=g.pop('last_clocks')
        opening=json.loads(g['opening']);g['competition_label']=game_label(settings,g['round'],opening)
        if last_clocks:
            g['clocks']=json.loads(last_clocks)
        else:
            clocks=tournament_clocks(settings,opening,profiles['white'],profiles['black'])
            g['clocks']={'white':clocks[True].snapshot(),'black':clocks[False].snapshot()}

    return {'total':total,'items':items}


def read_game_page(path,tid,reason='',offset=0,limit=100):
    db=sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=30);db.row_factory=sqlite3.Row
    try:
        db.execute('BEGIN')
        return game_page(db,tid,reason,offset,limit)
    finally:db.close()
