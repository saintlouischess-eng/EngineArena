"""One game and one selected attempt, read outside the tournament writer.

List the visible attempt identities for the switcher; never expand the other
attempts' move histories, diagnostics, profiles, stored settings or openings.
The committed snapshot fixes which attempt was official at the time of review.
"""
from __future__ import annotations

from contextlib import closing
import json
import chess

from .clock_audit import receipt
from .game_archive import all_moves,find
from .game_finder import connect
from .log_storage import read as recent_log
from .openings import opening_board
from .pgn_format import render_attempt
from .telemetry import clean


def _snapshot(db,gid,aid):
    row=db.execute('''SELECT g.tid,g.number,g.pair_no,g.leg,g.official,g.invalid,g.opening,
              json_extract(w.profile,'$.name') white_name,json_extract(b.profile,'$.name') black_name,
              json_extract(s.body,'$.chess960') chess960,json_extract(s.body,'$.paired') paired
              FROM games g JOIN participants w ON w.tid=g.tid AND w.slot=g.white
              JOIN participants b ON b.tid=g.tid AND b.slot=g.black
              JOIN run_settings s ON s.tid=g.tid WHERE g.id=?''',(gid,)).fetchone()
    if row is None:raise ValueError('Game no longer exists')
    game=dict(row)
    attempts=[dict(r) for r in db.execute('''SELECT id,seq,mode,ended,reason,result
                                 FROM attempts WHERE gid=? ORDER BY seq''',(gid,))]
    chosen=None
    if aid:
        chosen=next((a for a in attempts if a['id']==aid),None)
        if chosen is None:raise ValueError('Attempt does not belong to this game')
    elif attempts:
        latest=attempts[-1]
        if latest['ended'] is None or game['invalid']:
            chosen=latest
        else:
            chosen=next((a for a in attempts if a['id']==game['official']),latest)
    game.update(id=gid,attempts=attempts,selected=chosen['id'] if chosen else None)
    return game,chosen


def _clocks(value,controls):
    # A hundred-stage time control should travel once, not on every move.
    clocks=json.loads(value or '{}')
    result={}
    for side in ('white','black'):
        if side not in clocks:continue
        c=clocks[side]
        result[side]={k:c[k] for k in ('remaining','elapsed','moves','stage') if k in c}
        if 'control' in c:
            if side not in controls:controls[side]=c['control']
            elif controls[side]!=c['control']:result[side]['control']=c['control']
    return result


def read(path,gid,aid=None):
    with closing(connect(path)) as db:
        g,a=_snapshot(db,gid,aid)
        opening=json.loads(g.pop('opening'))
        board,history,warning=opening_board(opening,bool(g['chess960']))
        g.update(root=board.fen(),warning=warning,
                 opening={k:opening[k] for k in ('fen','name','eco','variation') if k in opening})
        timeline=[]
        for m in history:
            uci=m.uci()
            san=board.san_and_push(m)
            timeline.append({'san':san,'uci':uci,'fen':board.fen(),'info':{'source':'opening'}})
        g.update(book=len(timeline),moves=timeline,controls={})
        if a is None:return g
        aid=a['id']
        result=db.execute('SELECT detail,clocks FROM attempts WHERE id=? AND gid=?',(aid,gid)).fetchone()
        a['detail']=result[0]
        a['official']=not g['invalid'] and g['official']==aid
        audit=receipt(a|{'clocks':result[1]})
        if audit:a['clock_audit']=audit
        review=db.execute('SELECT body FROM delay_reviews WHERE aid=?',(aid,)).fetchone()
        if review:a['delay_review']=json.loads(review[0])
        for side,body in db.execute('''SELECT e.side,b.body FROM attempt_engines e
            JOIN engine_evidence b ON e.evidence=b.id WHERE e.aid=?''',(aid,)):
            runtime=json.loads(body)
            if runtime.get('cpu_gate')=='before_start':
                a.setdefault('cpu_assignment',{})[side]=runtime['affinity']
        bookmark=db.execute('SELECT note,created FROM game_marks WHERE tid=? AND aid=?',(g['tid'],aid)).fetchone()
        if bookmark:a['bookmark']=dict(bookmark)
        record=find(db,aid)
        if record and record.omitted:a['diagnostic_lines_omitted']=record.omitted
        for row in all_moves(db,aid,record):
            info=clean(json.loads(row['info']),row['elapsed'])
            item={k:row[k] for k in ('ply','uci','san','fen','elapsed')}
            item['info']={k:info[k] for k in ('source','book_name','cp','mate','score_bound','depth','nodes','nps','time',
                                'hashfull','tbhits','seldepth','wdl','pv') if k in info}
            item['clocks']=_clocks(row['clocks'],g['controls'])
            timeline.append(item)
        a['clocks']=_clocks(result[1],g['controls'])
        a['logs']=recent_log(db,aid)
        return g


def pgn(path,gid,aid):
    if not aid:raise ValueError('Choose a saved attempt.')
    with closing(connect(path)) as db:
        g,a=_snapshot(db,gid,aid)
        if a['ended'] is None:raise ValueError('The selected game is still in progress.')
        text=render_attempt(db,aid,export_options={'preset':'testing'})
        # One explicit snapshot tag prevents historical diagnostics and
        # superseded results from being mistaken for current tournament PGN.
        status='yes' if not g['invalid'] and g['official']==aid else 'no'
        tags,separator,moves=text.partition('\n\n')
        if not separator:raise ValueError('Saved game record not found')
        rows=tags.splitlines()
        return '\n'.join([*rows[:7],*sorted([*rows[7:],f'[OfficialAtExport "{status}"]'])])+separator+moves


def variation(path,gid,aid,ply):
    """Replay the engine's recorded PV from the position *before* its move.

    Do not substitute a new analysis, execute engines, guess missing moves or
    treat a reported PV as the line that was actually played.
    """
    from .game_finder import integer
    from .game_archive import move_source
    ply=integer(ply,1)
    with closing(connect(path)) as db:
        data=db.execute('''SELECT json_extract(g.opening,'$.fen'),json_extract(s.body,'$.chess960')
               FROM games g JOIN attempts a ON a.gid=g.id
               JOIN run_settings s ON s.tid=g.tid WHERE g.id=? AND a.id=?''',(gid,aid)).fetchone()
        if data is None:raise ValueError('Attempt does not belong to this game')
        record=find(db,aid)
        stream=record.moves() if record else move_source(db,aid)
        root=data[0];expected=1;move=None
        for row in stream:
            if row[0]!=expected:break
            if expected==ply:
                move=row
                break
            expected+=1;root=row[3]
        if move is None:raise ValueError('Saved move not found.')
        raw=json.loads(move[6])
        info=clean(raw,move[4])
        tokens=info.get('pv','').split()
        board=chess.Board(root,chess960=bool(data[1]))
        steps=[]
        for token in tokens:
            try:parsed=board.parse_uci(token)
            except (ValueError,TypeError):break
            if not parsed or board.is_game_over(claim_draw=False):break
            label=str(board.fullmove_number)+('.' if board.turn else '…')
            san=board.san_and_push(parsed)
            steps.append(dict(uci=parsed.uci(),san=san,fen=board.fen(),label=label))
        return dict(ply=ply,root=root,steps=steps,played=move[1],
                    matches=bool(steps) and steps[0]['uci']==move[1],
                    incomplete=len(steps)!=len(str(raw.get('pv') or '').split()))
