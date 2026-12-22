"""Workspace opening history. The single database writer owns all reservations."""
import hashlib
import json
import re
from functools import lru_cache

import chess

from .knockout import game_control
from .openings import position_key
from .rating_center import control
from .run_settings import openings

PREFIX = 'Opening history: '


class Blocked(ValueError):
    def __init__(self, tid, reason, detail=None):
        self.tid = tid
        self.detail = detail
        super().__init__(PREFIX + reason)


def digest(value):
    return hashlib.sha256(json.dumps(value, separators=(',', ':'), sort_keys=True,
                                     allow_nan=False).encode()).digest()


def build(profile):
    """Names, profile ids, executable paths and resource tuning are not builds."""
    fp = profile.get('fingerprints') or {}
    sha = (fp.get('executable') or {}).get('sha256') or profile.get('sha256')
    if not sha:
        sha = profile.get('unverified_identity') or profile.get('path') or profile.get('id') or profile.get('name')
    nets = profile.get('networks') if 'networks' in profile else [
        n.get('sha256') for n in fp.get('networks', [])]
    # Java launchers and multi-engine wrappers may share an executable.
    args = [str(a).replace('\\','/').split('/')[-1] if str(a).lower().endswith(
            ('.jar','.py','.exe','.dll')) else str(a) for a in (profile.get('args') or [])]
    roles = {k.lower():str(v).casefold() for k,v in (profile.get('options') or {}).items()
             if k.lower() in ('personality','engine personality','engine','engine name','use mcts')
             and str(v).strip().casefold() not in ('','default','<empty>','none','false')}
    return digest([str(sha).lower(), sorted(str(n).lower() for n in nets or [] if n), args, roles]).hex()


def clock(value):
    c = control(value)
    if c['kind']=='staged':
        return ['staged',c['repeat'],[[int(s.get('moves',0)),float(s['seconds']),
                                      float(s.get('increment',0))] for s in c['stages']]]
    if c['kind'] in ('nodes','depth'):
        return [c['kind'],c[c['kind']]]
    extra = float(c.get('delay',c.get('increment',0)))
    kind = 'sudden_death' if not extra and c['kind'] != 'movetime' else c['kind']
    return [kind,float(c['seconds']),extra]


def scope(players, clocks, variant):
    return digest([bool(variant),sorted((p,clock(tc)) for p,tc in zip(players,clocks,strict=True))])


@lru_cache(maxsize=8192)
def position(fen, variant):
    board = chess.Board(fen,chess960=variant)
    return digest(position_key(board))


def history_key(match, fen, variant):
    return hashlib.sha256(match + position(fen,variant)).digest()


def initialize(store, progress):
    db = store.db
    from .opening_controls import initialize as init_controls
    init_controls(db)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS opening_history(
      k BLOB PRIMARY KEY, owner BLOB NOT NULL) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS opening_gaps(
      gid TEXT PRIMARY KEY, matchup BLOB NOT NULL, owner BLOB NOT NULL, variant INTEGER NOT NULL
    ) WITHOUT ROWID;
    CREATE INDEX IF NOT EXISTS opening_gap_match ON opening_gaps(matchup);
    CREATE TABLE IF NOT EXISTS opening_history_state(
      singleton INTEGER PRIMARY KEY, scanned INTEGER, repeated INTEGER,
      substitutions INTEGER, restored INTEGER);
    """)
    if db.execute('SELECT 1 FROM opening_history_state WHERE singleton=1').fetchone():
        return
    progress('Checking past games for repeated openings')
    with store.tx():
        scanned = repeated = 0
        for tid,raw in db.execute('SELECT tid,body FROM run_settings'):
            settings = json.loads(raw)
            variant = bool(settings.get('chess960'))
            profiles = {}
            def side(slot):
                if slot not in profiles:
                    p = store.participant(tid,slot)
                    profiles[slot] = (build(p),p.get('time_control') or settings['time_control'])
                return profiles[slot]
            # Include withdrawn entries and superseded games. The reservation
            # belongs to the two original game ids, never to a reused pair number.
            rows = db.execute("""SELECT g.id,g.pair_no,g.white,g.black,
                    json_extract(g.opening,'$.fen'),json_extract(g.opening,'$.playoff_time_control'),
                    g.official IS NOT NULL OR EXISTS(SELECT 1 FROM attempts a WHERE a.gid=g.id)
                FROM games g WHERE g.tid=? AND g.white>=0 AND g.black>=0
                ORDER BY g.pair_no""",(tid,))
            from itertools import groupby
            for _,batch in groupby(rows,key=lambda r:r[1]):
                group=list(batch)
                owner=digest(sorted(r[0] for r in group))[:16]
                found=set()
                for gid,no,w,b,fen,playoff,played in group:
                    if not played:continue
                    scanned+=1
                    if scanned%25000==0:progress(f'Checking opening history · {scanned:,} games')
                    first,second=side(w),side(b)
                    clocks=[json.loads(playoff)]*2 if playoff else [first[1],second[1]]
                    match=scope([first[0],second[0]],clocks,variant)
                    k=history_key(match,fen,variant)
                    if k in found:continue
                    found.add(k)
                    if not db.execute('INSERT OR IGNORE INTO opening_history VALUES(?,?)',(k,owner)).rowcount:
                        repeated+=1
        # Early versions could delete a tournament while retaining ratings only.
        # A score is not a position. Block only this build/clock combination.
        missing=db.execute("""SELECT r.gid,r.tid,r.pair_no,w.body,b.body,c.body
            FROM rc_games r JOIN rc_entries w ON r.white=w.id JOIN rc_entries b ON r.black=b.id
            JOIN rc_conditions c ON r.conditions=c.id
            WHERE NOT EXISTS(SELECT 1 FROM games g WHERE g.id=r.gid)""")
        for gid,tid,pair,w,b,body in missing:
            cond=json.loads(body)
            variant=bool(cond.get('chess960'))
            match=scope([build(json.loads(w)),build(json.loads(b))],cond['controls'],variant)
            db.execute('INSERT OR IGNORE INTO opening_gaps VALUES(?,?,?,?)',
                       (gid,match,digest([tid,pair])[:16],int(variant)))
        db.execute('INSERT INTO opening_history_state VALUES(1,?,?,0,0)',(scanned,repeated))


def summary(store):
    return store.one("""SELECT scanned,repeated,substitutions,restored,
        (SELECT count(*) FROM opening_history) reserved,
        (SELECT count(*) FROM opening_gaps) unresolved,
        (SELECT count(DISTINCT matchup) FROM opening_gaps) affected
        FROM opening_history_state WHERE singleton=1""")


def restore(store, entries):
    """Import local evidence for retained games, never new game results."""
    if not isinstance(entries,dict) or not entries:
        raise ValueError('Choose a nonempty opening recovery file.')
    db=store.db
    recovered=0
    with store.tx():
        for gid,v in entries.items():
            info=db.execute("""SELECT x.matchup,x.owner,x.variant,r.aid,r.tid,r.pair_no,r.result
                FROM opening_gaps x JOIN rc_games r USING(gid) WHERE x.gid=? LIMIT 1""",(gid,)).fetchone()
            if not info:continue
            if not isinstance(v,dict):raise ValueError('Expected a game record with an opening.')
            if (v['aid'],v['tid'],v['pair'],v['result'])!=tuple(info[3:]):
                raise ValueError('Opening evidence does not match the recorded attempt.')
            board=chess.Board(v.get('start_fen',chess.STARTING_FEN),chess960=bool(info[2]))
            if not board.is_valid():raise ValueError('Invalid starting board in recovery file.')
            if not isinstance(v['moves'],list):raise ValueError('Expected an ordered list of opening moves.')
            for uci in v['moves']:
                move=board.parse_uci(uci)
                if not move:raise ValueError('Null move in opening evidence.')
                board.push(move)
            if position_key(board)!=position_key(chess.Board(v['fen'],chess960=bool(info[2]))):
                raise ValueError('The recorded moves do not reach the opening position.')
            k=history_key(info[0],board.fen(),bool(info[2]))
            db.execute('INSERT OR IGNORE INTO opening_history VALUES(?,?)',(k,info[1]))
            db.execute('DELETE FROM opening_gaps WHERE gid=?',(gid,))
            recovered+=1
        if recovered:
            db.execute('UPDATE opening_history_state SET restored=restored+? WHERE singleton=1',(recovered,))
    return dict(summary(store),imported=recovered)


def reserve(store,g,opening):
    """Claim both colors atomically before creating the first attempt."""
    db=store.db
    assert db.in_transaction
    tid=g['tid']
    settings_raw,count=db.execute('SELECT body,opening_count FROM run_settings WHERE tid=?',(tid,)).fetchone()
    settings=json.loads(settings_raw)
    variant=bool(settings.get('chess960'))
    rows=list(db.execute("""SELECT id,leg,white,black,opening FROM games
        WHERE tid=? AND pair_no=? ORDER BY leg""",(tid,g['pair_no'])))
    current=next(r for r in rows if r[0]==g['id'])
    if len(rows)>1 and (len(rows)!=2 or not settings['paired'] or
            rows[0][1]!=0 or rows[1][1]!=1 or rows[0][2:4]!=rows[1][2:4][::-1]):
        raise Blocked(tid,'The two legs are not a color reversal. Review the pairing.')
    # The match batch may already have changed both legs after reading this row.
    opening=json.loads(current[4])
    owner=digest(sorted(r[0] for r in rows))[:16]
    profiles=[store.participant(tid,i) for i in (g['white'],g['black'])]
    controls=[game_control(settings,p,opening) for p in profiles]
    match=scope([build(p) for p in profiles],controls,variant)
    def taken(fen):
        key=history_key(match,fen,variant)
        r=db.execute('SELECT owner FROM opening_history WHERE k=?',(key,)).fetchone()
        return key,r[0] if r else None
    key,prior=taken(opening['fen'])
    if prior==owner:
        return opening
    # The desktop always protects its schedules, including the default start.
    # Library clients can use anonymous placeholders to simulate a schedule.
    # A display name alone is not reliable evidence of a matching build.
    enforce=store.strict_openings or all(re.fullmatch('[0-9a-fA-F]{64}',
        (p.get('fingerprints') or {}).get('executable',{}).get('sha256') or
        p.get('sha256') or '') for p in profiles)
    label=' vs '.join(p.get('name','Engine') for p in profiles)
    gap=enforce and db.execute('SELECT 1 FROM opening_gaps WHERE matchup=? LIMIT 1',(match,)).fetchone()
    if enforce and (gap or prior):
        from .opening_controls import mode, signature, granted
        if any(position(json.loads(r[4])['fen'],variant)!=position(opening['fen'],variant) for r in rows):
            raise Blocked(tid,'The two legs have different positions. Review the pairing.')
        policy=mode(settings)
        started=bool(db.execute("""SELECT 1 FROM games g JOIN attempts a ON a.gid=g.id
                WHERE g.tid=? AND g.pair_no=? LIMIT 1""",(tid,g['pair_no'])).fetchone())
        fixed=settings.get('opening_policy')=='fixed' or count<=1
        reason='missing' if gap else 'started' if started else 'fixed' if fixed else 'repeat'
        def stop(code,message):
            detail=dict(reason=code,pair=g['pair_no'],number=g['number'],slots=[g['white'],g['black']],clocks=controls,
                        match=match.hex(),signature=signature(g,key).hex(),fen=opening['fen'],started=started)
            raise Blocked(tid,label+message,detail)
        if granted(store,g,key,owner,policy,reason):
            if prior is None:db.execute('INSERT INTO opening_history VALUES(?,?)',(key,owner))
            return opening
        if gap:stop('missing',' has older results without a recorded opening at this time control. Restore the missing opening evidence or review the exception.')
        if started:stop('started',' has a historical collision on a started pair. Review the recorded games.')
        if policy=='warn':stop(reason,' has already used this position. Review the proposed repeat before play.')
        pool=openings(store,tid) if not fixed else ()
        start=int(opening.get('selection',0))
        selected=None
        for offset in range(1,len(pool)):
            index=(start+offset)%len(pool)
            item=pool[index]
            newkey,existing=taken(item['fen'])
            if existing is None:
                selected=(item,newkey,index,offset)
                break
        if selected is None:
            extras=db.execute('SELECT item FROM opening_spares WHERE tid=? ORDER BY seq',(tid,))
            for ordinal,(raw,) in enumerate(extras):
                item=json.loads(raw)
                newkey,existing=taken(item['fen'])
                if existing is None:
                    selected=(dict(item,supplement=ordinal+1),newkey,count+ordinal,len(pool)+ordinal)
                    break
        if selected is None:
            if fixed:stop('fixed',' has already used this position. Choose a fresh opening.')
            stop('exhausted',' has used every available opening at this clock. Supply more positions or review the repeat.')
        item,key,index,offset=selected
        prior=None
        fields=('seed','assignment','opening_policy','pool_pass','ko_opening_progression',
                'competition_stage','playoff_stage','playoff_time_control')
        updated={k:v for k,v in item.items() if k not in fields}
        updated.update({k:opening[k] for k in fields if k in opening})
        updated.update(selection=index,history_original_selection=start,history_skipped=offset)
        db.execute('UPDATE games SET opening=? WHERE tid=? AND pair_no=?',
                   (json.dumps(updated,separators=(',',':'),ensure_ascii=False),tid,g['pair_no']))
        db.execute('UPDATE opening_history_state SET substitutions=substitutions+1 WHERE singleton=1')
        store.audit(tid,'opening_reassigned',dict(pair=g['pair_no'],original=start,selected=index,skipped=offset))
        opening=updated
    if prior is None:
        db.execute('INSERT INTO opening_history VALUES(?,?)',(key,owner))
    return opening
