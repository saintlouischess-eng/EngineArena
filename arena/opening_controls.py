"""Tournament-scoped exceptions. No permission is stored on a shared history key."""
import json
import time
import uuid

from .opening_history import PREFIX, digest, position

MODES = ('strict', 'warn', 'disabled')
REASONS = ('repeat', 'fixed', 'exhausted', 'started', 'missing')


def mode(settings):
    value = settings.get('opening_protection', 'strict')
    if value not in MODES:
        raise ValueError('Choose Strict, Warn or Disabled for opening protection.')
    return value


def initialize(db):
    db.executescript("""
        CREATE INDEX IF NOT EXISTS opening_decision_log ON audit(tid,id) WHERE action='opening_decision';
        CREATE TABLE IF NOT EXISTS opening_blocks(
            tid TEXT PRIMARY KEY, ticket TEXT NOT NULL, detail TEXT NOT NULL
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS opening_exceptions(
            tid TEXT, pair_no INTEGER, signature BLOB, owner BLOB,
            reason TEXT NOT NULL, policy TEXT NOT NULL, created REAL NOT NULL,
            PRIMARY KEY(tid,pair_no,signature)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS opening_spares(
            seq INTEGER PRIMARY KEY, tid TEXT NOT NULL, pos BLOB NOT NULL, item TEXT NOT NULL,
            UNIQUE(tid,pos));
        CREATE INDEX IF NOT EXISTS opening_spares_order ON opening_spares(tid,seq);
        CREATE TRIGGER IF NOT EXISTS opening_controls_delete AFTER DELETE ON tournaments
        BEGIN
            DELETE FROM opening_blocks WHERE tid=OLD.id;
            DELETE FROM opening_exceptions WHERE tid=OLD.id;
            DELETE FROM opening_spares WHERE tid=OLD.id;
        END;
    """)


def audit_summary(view,tid,settings):
    from datetime import datetime,timezone
    changes=[]
    result=dict(mode=mode(settings),added=0,once=0,disabled=0,pending=0,changes=changes,ranges=[])
    if not view.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='opening_exceptions'"):
        result['mode']='Not recorded'
        return result
    for policy,used,n in view.db.execute('''SELECT policy,owner IS NOT NULL,count(*)
            FROM opening_exceptions WHERE tid=? GROUP BY 1,2''',(tid,)):
        result[policy if used else 'pending']+=n
    result['added']=view.one('SELECT count(*) n FROM opening_spares WHERE tid=?',(tid,))['n']
    # Record every assignment without expanding a repeated million-game test
    # into a million HTML table rows. Pair numbers are one-based in the UI.
    spans={}
    for pair,reason,policy in view.db.execute('''SELECT pair_no,reason,policy FROM opening_exceptions
            WHERE tid=? AND owner IS NOT NULL ORDER BY pair_no''',(tid,)):
        parts=spans.setdefault((policy,reason),[])
        if parts and pair==parts[-1][1]:parts[-1][1]+=1
        else:parts.append([pair+1,pair+1])
    for (policy,reason),parts in spans.items():
        result['ranges'].append([policy,reason,', '.join(str(i) if i==j else f'{i}–{j}' for i,j in parts)])
    for created,raw in view.db.execute("""SELECT created,body FROM audit
            WHERE tid=? AND action='opening_decision' ORDER BY id""",(tid,)):
        d=json.loads(raw)
        changes.append([datetime.fromtimestamp(created,timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),
                        d['decision'],d['before'],d['after'],d['pair']+1 if d['pair'] is not None else '—',
                        d['reason'] or '—',d['added']])
    return result


def signature(g, key):
    # Scheduling can roll back an implicit pair, then allocate new game IDs.
    # Tie permission to the pairing, both slots, builds, clocks and position.
    return digest([g['tid'], g['pair_no'], sorted([g['white'],g['black']]), key.hex()])


def remember(store, tid, detail):
    store.db.execute('DELETE FROM opening_blocks WHERE tid=?',(tid,))
    if detail:
        store.db.execute('INSERT INTO opening_blocks VALUES(?,?,?)',
                         (tid, uuid.uuid4().hex, json.dumps(detail)))
        store.audit(tid, 'opening_paused', {'pair':detail['pair'], 'reason':detail['reason']})


def blocked(store, t):
    if not t['note'].startswith(PREFIX):
        return None
    row=store.one('SELECT ticket,detail FROM opening_blocks WHERE tid=?',(t['id'],))
    if not row:return None
    return dict(json.loads(row['detail']),ticket=row['ticket'])


def granted(store, g, key, owner, policy, reason):
    """Called only on a conflict, within the same transaction as the game claim."""
    params=(g['tid'],g['pair_no'],signature(g,key))
    row=store.one('SELECT owner,reason FROM opening_exceptions WHERE tid=? AND pair_no=? AND signature=?',params)
    if row:
        if row['owner'] is not None:
            return row['owner']==owner
        if row['reason']!=reason and reason=='missing':
            return False
        store.db.execute('UPDATE opening_exceptions SET owner=? WHERE tid=? AND pair_no=? AND signature=?',
                         (owner,*params))
        return True
    if policy!='disabled':return False
    store.db.execute('INSERT INTO opening_exceptions VALUES(?,?,?,?,?,?,?)',
                     (*params,owner,reason,'disabled',time.time()))
    return True


def preflight(store,tid,body):
    if store.failure or store.startup_pending or store.maintenance_state.get('busy'):
        raise ValueError('Resolve saving or recovery problems before changing tournament options.')
    t=store.runtime_tournament(tid)
    if t['state']!='paused' or t['dependency'] or store.one(
        "SELECT 1 FROM games WHERE tid=? AND state='running' LIMIT 1",(tid,)):
        raise ValueError('Pause and drain this tournament and resolve dependencies first.')
    if type(body.get('revision')) is not int or body['revision']!=t['setup_revision']:
        raise ValueError('The setup changed. Run diagnostics again.')
    h=blocked(store,t)
    if body.get('ticket')!=(h or {}).get('ticket'):
        raise ValueError('The blocked pairing changed. Run diagnostics again.')
    if body.get('confirmed') is not True:raise ValueError('Confirm the opening decision first.')
    if body.get('action') not in ('once','mode','supply'):raise ValueError('Unknown opening decision.')
    if body['action']=='mode' and body.get('mode') not in MODES:raise ValueError('Invalid protection mode.')
    if body['action']=='once' and (not h or h['reason'] not in REASONS):
        raise ValueError('No eligible blocked pairing. Retry the tournament once to identify it.')
    if body['action']=='supply' and (not h or h['reason'] not in ('exhausted','repeat','fixed') or h['started']):
        raise ValueError('Only an unstarted repeated opening can be replaced.')
    return t,h


def change(store,tid,body,spares=None):
    """Never alter a game result, a started position, or a global reservation."""
    from .store import encode
    with store.tx():
        t,h=preflight(store,tid,body)
        action=body['action']
        old=mode(t['settings']);new=old;added=0
        if action=='once':
            if store.one('SELECT 1 FROM opening_exceptions WHERE tid=? AND pair_no=? AND signature=?',
                         (tid,h['pair'],bytes.fromhex(h['signature']))):
                raise ValueError('An exception already exists for this pairing. Check opening history.')
            store.db.execute('INSERT INTO opening_exceptions VALUES(?,?,?,?,?,?,?)',
                (tid,h['pair'],bytes.fromhex(h['signature']),None,h['reason'],'once',time.time()))
        elif action=='mode':
            new=body['mode']
            if new==old:raise ValueError('That mode is already selected.')
        else:
            if not spares:raise ValueError('Choose a file with additional positions.')
            new='strict'
            # Supplementary positions are fallbacks. Never reshuffle the frozen assignments.
            for pos,item in spares:
                if position(item['fen'],bool(t['settings'].get('chess960')))!=pos:
                    raise ValueError('The opening file changed during import.')
                added+=store.db.execute('INSERT OR IGNORE INTO opening_spares(tid,pos,item) VALUES(?,?,?)',
                                        (tid,pos,encode(item))).rowcount
            if not added:raise ValueError('No new unused positions for this pairing were found.')
        if new!=old:
            # Keep paged catalogues compressed. The run_settings trigger refreshes
            # the cached policy and settings_hash accounts for changed conditions.
            store.db.execute("UPDATE tournaments SET settings=json_set(settings,'$.opening_protection',?) WHERE id=?",(new,tid))
            store.db.execute('DELETE FROM opening_exceptions WHERE tid=? AND owner IS NULL',(tid,))
        store.db.execute('UPDATE tournaments SET setup_revision=setup_revision+1 WHERE id=?',(tid,))
        if t['note'].startswith(PREFIX):
            store.db.execute("UPDATE tournaments SET note='' WHERE id=?",(tid,))
            store.db.execute('DELETE FROM opening_blocks WHERE tid=?',(tid,))
        store.db.execute('INSERT INTO report_revisions VALUES(?,1) ON CONFLICT(tid) DO UPDATE SET revision=revision+1',(tid,))
        event={'decision':action,'before':old,'after':new,'added':added,'pair':h['pair'] if h else None,
               'reason':h['reason'] if h else None}
        store.audit(tid,'opening_decision',event)
    return event


def available_spares(store,tid,hold,variant,items):
    """Validate candidate positions on a read-only connection outside the writer."""
    from .opening_history import history_key
    import chess
    match=bytes.fromhex(hold['match'])
    result=[]
    for raw in items:
        board=chess.Board(raw['fen'],chess960=variant)
        if not board.is_valid() or board.is_game_over():continue
        key=history_key(match,raw['fen'],variant)
        if store.one('SELECT 1 FROM opening_history WHERE k=?',(key,)):continue
        item={x:raw[x] for x in ('fen','moves','start_fen','name','eco','variation') if x in raw}
        result.append((position(item['fen'],variant),item))
    if not result:raise ValueError('No unused playable positions for this matchup at this clock. Choose another file or depth.')
    return result
