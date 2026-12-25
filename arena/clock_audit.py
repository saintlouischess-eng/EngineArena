"""Clock evidence for the terminating search, separate from legal moves.

The stored elapsed value of an older failed search could include GUI handling
time. Prefer a current structured receipt or the original referee message.
Never infer a bestmove receipt or compensate by changing an archived result.
"""
import json
import math
import re

REPLY=re.compile(r'Move took (\d+\.\d{6})s, allowance (\d+\.\d{6})s')
WAITED=re.compile(r'(timeout|hang): elapsed (\d+\.\d{6})s, allowance (\d+\.\d{6})s; command: ')
HEADERS=('SearchFailureSide','SearchEnd','SearchAllowanceSeconds','SearchElapsedSeconds',
         'SearchLateSeconds','SearchHandlingSeconds','ClockBeforeSeconds','TimeToleranceSeconds','MoveOverheadSeconds')


def timing(kind,elapsed,limit,processed=None):
    return dict(kind=kind,elapsed=elapsed,allowance=max(0.,limit),
                late_by=max(0.,elapsed-limit) if kind=='late_reply' else None,
                processed_after=processed)


def shutdown_evidence(data, engine):
    """Save late pipe activity separately. Shutdown can itself elicit a move."""
    if not data or data.get('kind')!='deadline' or engine.search_started is None:
        return
    receipt=getattr(engine.search,'receipt',None)
    move=receipt.snapshot() if receipt is not None else None
    quit_at=getattr(getattr(engine.process,'stdin',None),'quit_started',None)
    if quit_at is not None:
        data['quit_at']=max(0.,quit_at-engine.search_started)
    if move is not None:
        data['pipe_at']=max(0.,move[1]-engine.search_started)
        if quit_at is not None:
            data['after_quit']=move[1]>=quit_at


def receipt(attempt,*,legacy=True):
    if attempt.get('reason') not in ('timeout','hang') or attempt.get('result') not in ('1-0','0-1'):
        return None
    side='white' if attempt['result']=='0-1' else 'black'
    clocks=attempt.get('clocks')
    try:
        values=json.loads(clocks) if isinstance(clocks,str) else clocks
        recorded=(values or {}).get(side,{}).get('search_failure')
        if recorded and recorded.get('kind') in ('late_reply','deadline','before_search'):
            if not all(isinstance(recorded.get(k),(int,float)) and math.isfinite(recorded[k]) and
                       recorded[k]>=0 for k in ('elapsed','allowance')):
                return None
            return dict(recorded,side=side,legacy=False)
    except (TypeError,ValueError,AttributeError,OverflowError):
        return None
    if not legacy:return None
    detail=attempt.get('detail') or ''
    if m:=REPLY.fullmatch(detail):
        item=timing('late_reply',float(m[1]),float(m[2]))
        if item['late_by']==0:item['late_by']=None  # Below the saved precision.
    elif (m:=WAITED.match(detail)) and m[1]==attempt['reason']:
        item=timing('deadline',float(m[2]),float(m[3]))
    else:return None
    if not all(math.isfinite(item[k]) for k in ('elapsed','allowance')):return None
    return item|dict(side=side,legacy=True)


def headers(attempt):
    # Regeneration for old workspaces never creates tags from rounded text.
    data=receipt(attempt,legacy=False)
    if not data:return {}
    out={'SearchFailureSide':data['side'].title(),'SearchEnd':data['kind']}
    for field,tag in zip(('allowance','elapsed','late_by','processed_after','clock_before','tolerance','overhead'),HEADERS[2:],strict=True):
        value=data.get(field)
        if isinstance(value,(int,float)) and math.isfinite(value):
            out[tag]=format(value,'.9f').rstrip('0').rstrip('.')
    return out
