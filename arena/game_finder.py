"""Indexed, keyset-paged official games, paired openings and private notes.

Readers never instantiate Store or materialise all of a tournament's games.
Filters and links use recorded participant slots, including withdrawn entries.
"""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from .models import FAILURES

PAGE=40
NOTE_MAX=1600
MAX_NUMBER=2**63-1
BLOCK=256


def backfill(db):
    # One hint per distinct combination within 256 game numbers. It is much
    # smaller than another per-game index and quickly rejects rare or absent
    # endings, even with interleaved tournaments in the same workspace.
    db.execute(f'''INSERT OR IGNORE INTO finder_blocks(tid,block,result,reason)
        SELECT g.tid,g.number/{BLOCK},coalesce(a.result,''),coalesce(a.reason,'')
        FROM games g CROSS JOIN attempts a ON a.id=g.official
        WHERE g.official IS NOT NULL''')


def _index_blocks(db):
    if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='finder_blocks'").fetchone():
        return
    # Replaced and withdrawn results may leave harmless extra hits. Every
    # match is confirmed against the authoritative official attempt below.
    # Omitting a newly official result would be unsafe, so create and fill
    # all tables and triggers in a single crash-safe transaction.
    db.execute('BEGIN IMMEDIATE')
    try:
        db.execute('''CREATE TABLE finder_blocks(tid TEXT NOT NULL,block INTEGER NOT NULL,
            result TEXT NOT NULL,reason TEXT NOT NULL,PRIMARY KEY(tid,block,result,reason)) WITHOUT ROWID''')
        for name,action in (('insert','INSERT'),('change','UPDATE OF tid,number,official')):
            db.execute(f'''CREATE TRIGGER find_game_{name} AFTER {action} ON games
             WHEN NEW.official IS NOT NULL BEGIN
              INSERT INTO finder_blocks
                  SELECT NEW.tid,NEW.number/{BLOCK},coalesce(result,''),coalesce(reason,'')
                    FROM attempts WHERE id=NEW.official
                  ON CONFLICT DO NOTHING;
             END''')
        for name,action in (('insert','INSERT'),('change','UPDATE OF result,reason,gid,id')):
            db.execute(f'''CREATE TRIGGER find_attempt_{name} AFTER {action} ON attempts
             WHEN NEW.result IS NOT NULL BEGIN
              INSERT INTO finder_blocks
                  SELECT tid,number/{BLOCK},NEW.result,coalesce(NEW.reason,'')
                  FROM games WHERE id=NEW.gid AND official=NEW.id
                  ON CONFLICT DO NOTHING;
             END''')
        db.execute('''CREATE TRIGGER find_tournament_delete AFTER DELETE ON tournaments
                         BEGIN DELETE FROM finder_blocks WHERE tid=OLD.id; END''')
        backfill(db)
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _blocks(db,tid,before,reason,outcome):
    where=['tid=?','block<=?'];params=[tid,(before-1)//BLOCK]
    if reason:
        where.append('reason=?');params.append(reason)
    if outcome in ('win','loss','decisive'):
        where.append("result IN ('1-0','0-1')")
    elif outcome!='any':
        where.append('result=?')
        params.append({'white':'1-0','black':'0-1','draw':'1/2-1/2'}[outcome])
    sql='SELECT DISTINCT block FROM finder_blocks WHERE '+' AND '.join(where)+' ORDER BY block DESC'
    # Coalesce a short run for common filters while retaining an early stop.
    low=high=None
    for (block,) in db.execute(sql,params):
        if low is None:
            low=high=block
        elif block==low-1 and high-block<16:
            low=block
        else:
            yield low*BLOCK,min(before,(high+1)*BLOCK)
            low=high=block
    if low is not None:
        yield low*BLOCK,min(before,(high+1)*BLOCK)


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS game_marks(
          tid TEXT NOT NULL, aid TEXT NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
          gid TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
          created REAL NOT NULL, note TEXT NOT NULL, PRIMARY KEY(tid,aid)) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS marks_game ON game_marks(gid);
        CREATE INDEX IF NOT EXISTS finder_white ON games(tid,white,number,black)
           WHERE invalid=0 AND official IS NOT NULL;
        CREATE INDEX IF NOT EXISTS finder_black ON games(tid,black,number,white)
           WHERE invalid=0 AND official IS NOT NULL;
    ''')
    _index_blocks(db)


def mark(store,tid,gid,aid,body):
    if not isinstance(body,dict):raise ValueError('Expected a bookmark object.')
    note=body.get('note','')
    if not isinstance(note,str) or len(note)>NOTE_MAX or '\0' in note:
        raise ValueError('Notes are limited to 1,600 text characters.')
    if type(body.get('saved')) is not bool:raise ValueError('Choose whether to save the attempt.')
    item=store.one('''SELECT 1 FROM attempts a JOIN games g ON a.gid=g.id
                      WHERE g.tid=? AND a.gid=? AND a.id=?''',(tid,gid,aid))
    if not item:raise ValueError('The attempt does not belong to this game and tournament.')
    with store.tx():
        if body['saved']:
            store.db.execute('''INSERT INTO game_marks VALUES(?,?,?,?,?) ON CONFLICT(tid,aid)
                 DO UPDATE SET note=excluded.note''',(tid,aid,gid,time.time(),note.strip()))
        else:store.db.execute('DELETE FROM game_marks WHERE tid=? AND gid=? AND aid=?',(tid,gid,aid))
    return {'saved':body['saved'],'note':note.strip() if body['saved'] else ''}


def connect(path):
    db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=10)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    db.execute('BEGIN')
    return db


def integer(value,minimum=0,maximum=MAX_NUMBER):
    if isinstance(value,bool) or not (isinstance(value,int) or isinstance(value,str) and value.isascii() and value.isdecimal()):
        raise ValueError('Use a whole game, pair or participant number.')
    n=int(value)
    if not minimum<=n<=maximum:raise ValueError('Number outside the valid range.')
    return n


def _player(db,tid,slot):
    if slot in (None,''):return None
    slot=integer(slot)
    if not db.execute('SELECT 1 FROM participants WHERE tid=? AND slot=?',(tid,slot)).fetchone():
        raise ValueError('Choose a participant from this tournament.')
    return slot


def _tournament(db,tid):
    r=db.execute('''SELECT t.name, json_extract(s.body,'$.paired') paired,
                     json_extract(s.body,'$.format') format FROM tournaments t
                     JOIN run_settings s ON t.id=s.tid WHERE t.id=?''',(tid,)).fetchone()
    if r is None:raise ValueError('Tournament not found')
    return r


def _roster(db,tid,settings,q):
    search=q.get('q','')
    if not isinstance(search,str) or len(search)>200:raise ValueError('Use a shorter engine name.')
    # Casefold in Python for international engine names. Stop at a bounded
    # number of matches, even if the participant count is very large.
    needle=search.strip().casefold()
    names=[]
    # Deep links into a roster larger than the picker page must keep both
    # exact slot IDs, even when a name is duplicated or has been withdrawn.
    for k in ('first','second'):
        slot=_player(db,tid,q.get(k))
        if slot is not None and not any(p['slot']==slot for p in names):
            label=db.execute("SELECT json_extract(profile,'$.name') FROM participants WHERE tid=? AND slot=?",
                             (tid,slot)).fetchone()[0]
            names.append({'slot':slot,'name':label})
    pinned=set(p['slot'] for p in names)
    identifier=needle[1:] if needle.startswith('#') and needle[1:].isdecimal() else None
    for slot,name in db.execute("""SELECT slot,json_extract(profile,'$.name') FROM participants
                                WHERE tid=? ORDER BY slot""",(tid,)):
        if slot in pinned:continue
        matches=(identifier==str(slot+1) if identifier else not needle or needle in (name or '').casefold() or needle==str(slot+1))
        if matches:
            names.append({'slot':slot,'name':name})
            if len(names)>1000:break
    return {'players':names[:1000],'more':len(names)>1000,'paired':bool(settings['paired']),
            'name':settings['name'],'marks':db.execute('SELECT count(*) FROM game_marks WHERE tid=?',(tid,)).fetchone()[0]}


def _rows(db,tid,q):
    first=_player(db,tid,q.get('first'));second=_player(db,tid,q.get('second'))
    color=q.get('color','either')
    outcome=q.get('result','any')
    reason=q.get('reason','')
    if color not in ('white','black','either'):raise ValueError('Choose a valid color.')
    if outcome not in ('any','decisive','white','black','win','loss','draw'):
        raise ValueError('Choose a valid result.')
    if first is None and (second is not None or color!='either' or outcome in ('win','loss')):
        raise ValueError('Choose the first engine before filtering by opponent, color or score.')
    if second==first and first is not None:raise ValueError('Choose a different opponent.')
    if reason not in (*FAILURES,'','failed','checkmate','stalemate','threefold_repetition','insufficient_material',
                      'fifty_moves','resign_adjudication','draw_adjudication','max_plies_adjudication','manual_adjudication'):
        raise ValueError('Choose a valid termination filter.')
    marks=q.get('marked','0')=='1'
    before=integer(q.get('before',MAX_NUMBER))
    seq=integer(q.get('seq',MAX_NUMBER))
    number=integer(q['number'],1)-1 if q.get('number') else None
    pair=integer(q['pair'],1)-1 if q.get('pair') else None
    colors=[color] if color!='either' else (['white','black'] if first is not None else ['white'])
    issues_only=reason in (*FAILURES,'failed') and pair is None and number is None
    by_block=(not marks and not issues_only and number is None and pair is None and
              (bool(reason) or outcome!='any') and
              db.execute("SELECT 1 FROM sqlite_schema WHERE name='finder_blocks' AND type='table'").fetchone() is not None)
    queries=[];args=[];ranges=[]
    for side in colors:
        opposite='white' if side=='black' else 'black'
        must_read_attempt=marks or bool(reason) or outcome!='any'
        if marks:
            source='game_marks m CROSS JOIN games g ON g.id=m.gid CROSS JOIN attempts a ON a.id=m.aid AND a.gid=g.id'
            predicate=['m.tid=?','g.tid=m.tid','(g.number,a.seq)<(?,?)']
            args.extend([tid,before,seq])
        else:
            source='games g'
            if pair is not None and number is None:
                # With ORDER BY number SQLite may otherwise walk a whole
                # season backwards just to return two games from one pair.
                source+=' INDEXED BY games_pair'
            elif issues_only:
                # Use the rowid shortlist produced by attempts_issues below.
                source+=' NOT INDEXED'
            elif first is not None and number is None:
                source+=' INDEXED BY finder_'+side
            if must_read_attempt:source+=' CROSS JOIN attempts a ON a.id=g.official'
            predicate=['g.tid=?','g.invalid=0','g.official IS NOT NULL','g.number<?']
            args.extend([tid,before])
            if by_block:
                ranges.append(len(args)-1)
                predicate.append('g.number>=?');args.append(0)
            if issues_only:
                from .history import issues
                source_sql,source_args=issues(reason,tid)
                predicate.append('g.rowid IN (SELECT rid FROM ('+source_sql+'))')
                args.extend(source_args)
        if first is not None:
            predicate.append('g.'+side+'=?');args.append(first)
            if side=='black' and color=='either':
                # In self-play the shared seat is counted once, as White.
                predicate.append('g.white<>g.black')
        if second is not None:
            predicate.append('g.'+opposite+'=?');args.append(second)
        if outcome=='decisive':predicate.append("a.result IN ('1-0','0-1')")
        elif outcome!='any':
            match={'white':'1-0','black':'0-1','draw':'1/2-1/2',
                   'win':'1-0' if side=='white' else '0-1',
                   'loss':'0-1' if side=='white' else '1-0'}
            predicate.append('a.result=?');args.append(match[outcome])
        if reason=='failed':
            predicate.append('a.reason IN ('+','.join('?' for _ in FAILURES)+')');args.extend(FAILURES)
        elif reason:
            predicate.append('a.reason=?');args.append(reason)
        if number is not None:
            predicate.append('g.number=?');args.append(number)
        if pair is not None:
            predicate.append('g.pair_no=?');args.append(pair)
        fields='a.id aid,a.seq seq' if marks else 'g.official aid,0 seq'
        queries.append('SELECT g.rowid rid,g.number number,'+fields+' FROM '+source+' WHERE '+' AND '.join(predicate))
    order=' ORDER BY number DESC'+(',seq DESC' if marks else '')
    statement=' UNION ALL '.join(queries)+order+' LIMIT ?'
    items=[]
    for low,high in (_blocks(db,tid,before,reason,outcome) if by_block else [(0,before)]):
        for bound in ranges:args[bound:bound+2]=[high,low]
        items.extend(dict(row) for row in db.execute(statement,(*args,PAGE+1-len(items))))
        if len(items)>PAGE:break
    result=[]
    for link in items[:PAGE]:
        row=db.execute('''SELECT g.id,g.number,g.pair_no,g.leg,g.white,g.black,g.invalid,g.official,
                a.id attempt,a.seq,a.result,a.reason,a.mode,a.ended,
                json_extract(g.opening,'$.name') opening,
                coalesce(r.plies,(SELECT count(*) FROM moves m WHERE m.aid=a.id)) plies,
                json_extract(w.profile,'$.name') white_name,
                json_extract(b.profile,'$.name') black_name,k.note
            FROM games g JOIN attempts a ON a.gid=g.id AND a.id=?
            JOIN participants w ON w.tid=g.tid AND w.slot=g.white
            JOIN participants b ON b.tid=g.tid AND b.slot=g.black
            LEFT JOIN game_records r ON r.aid=a.id
            LEFT JOIN game_marks k ON k.tid=g.tid AND k.aid=a.id
            WHERE g.rowid=?''',(link['aid'],link['rid'])).fetchone()
        if row is None:raise ValueError('Missing game or participant record.')
        item=dict(row)
        item['is_official']=not item.pop('invalid') and item['attempt']==item['official']
        result.append(item)
    more=len(items)>PAGE
    return {'items':result,'more':more,
            'next':{'before':result[-1]['number'],'seq':result[-1]['seq']} if more else None}


def read(path,tid,query):
    with closing(connect(path)) as db:
        settings=_tournament(db,tid)
        if query.get('view')=='roster':return _roster(db,tid,settings,query)
        return _rows(db,tid,query)


def pair(path,tid,number,export=False):
    """An exact opening pair identified by its scheduled number, not by date."""
    from .game_archive import find
    with closing(connect(path)) as db:
        t=_tournament(db,tid)
        if not t['paired']:raise ValueError('This tournament is not paired.')
        k=integer(number,1)-1
        items=[]
        for row in db.execute('''SELECT g.number,g.id,g.leg,g.white,g.black,g.official,g.state,g.opening,
                 json_extract(w.profile,'$.name') white_name,json_extract(b.profile,'$.name') black_name,
                 a.result,a.reason,a.clocks
                FROM games g JOIN participants w ON w.tid=g.tid AND w.slot=g.white
                JOIN participants b ON b.tid=g.tid AND b.slot=g.black
                LEFT JOIN attempts a ON a.id=g.official WHERE g.tid=? AND g.pair_no=?
                AND g.invalid=0 ORDER BY g.leg LIMIT 3''',(tid,k)):
            g=dict(row)
            opening=json.loads(g.pop('opening'))
            g['opening']=opening.get('name','');g['start']=opening['fen']
            g['clocks']=json.loads(g['clocks'] or '{}')
            g.update(fen=g['start'],plies=0,last_move=None,last_san=None)
            if g['official']:
                record=find(db,g['official'])
                if record:
                    last=None
                    for ply,uci,san,fen,*_ in record.moves():last=(ply,uci,san,fen)
                else:
                    last=db.execute('SELECT ply,uci,san,fen FROM moves WHERE aid=? ORDER BY ply DESC LIMIT 1',
                                    (g['official'],)).fetchone()
                if last:
                    g.update(plies=last[0],last_move=last[1],last_san=last[2],fen=last[3])
            items.append(g)
        if not items:raise ValueError('No current games for this opening pair.')
        if len(items)>2:raise ValueError('More than two current games share this pair number.')
        matched=(len(items)==2 and [g['leg'] for g in items]==[0,1] and
                 items[0]['white']==items[1]['black'] and items[0]['black']==items[1]['white']
                 and items[0]['start']==items[1]['start'])
        complete=matched and all(g['official'] and g['result'] in ('1-0','0-1','1/2-1/2') for g in items)
        if export:
            if not complete:raise ValueError('Both official games are required for a pair export.')
            from .pgn_format import render_attempt,PgnContext
            context=PgnContext(db,tid)
            return ''.join(render_attempt(db,g['official'],context=context,export_options={'preset':'testing'}) for g in items)
        score=None
        if complete and items[0]['white']!=items[0]['black']:
            w={'1-0':1,'1/2-1/2':.5,'0-1':0}
            score=w[items[0]['result']]+1-w[items[1]['result']]
        return {'pair':k+1,'matched':matched,'complete':bool(complete),'games':items,
                'first_engine_score':score,'name':t['name']}
