"""Mergeable, optional technical measurements for immutable attempts.

The diagram, move, clock, and diagnostic evidence remains independent. A
missing summary or different summary version falls back to the move reader.
These values never control a clock, an adjudication or a rating.
"""
from __future__ import annotations

import json
import math

from .record_codec import HEADER, TRAILER, VERSION, BadRecord, _frame, frames
from .telemetry import clean

MIN_PLIES=24
SUMMARY_FORMAT=1
SUM_FIELDS=('moves','timed_nodes','timed_seconds','timed_moves','reported_nodes',
            'reported_seconds','reported_moves','low_clock','negative_clock',
            'cp_moves','mate_moves','wdl_moves','invalid_values')


def blank(clocked=True):
    return {**dict.fromkeys(SUM_FIELDS,0),'metrics':{},'clocked':clocked}


def numeric(value, minimum=0, maximum=None):
    return (isinstance(value,(int,float)) and not isinstance(value,bool)
            and math.isfinite(value) and (minimum is None or value>=minimum)
            and (maximum is None or value<=maximum))


def add(bucket,key,value):
    dest=bucket['metrics']
    item=dest.get(key)
    if item is None:
        dest[key]=dict(count=1,sum=value,min=value,max=value)
    else:
        item['count']+=1
        item['sum']+=value
        item['min']=min(item['min'],value)
        item['max']=max(item['max'],value)


def observe(b,side,elapsed,raw,clocks):
    info=clean(json.loads(raw or '{}'),elapsed)
    b['invalid_values']+=len(info.get('invalid_metrics',{}))
    if info.get('source')=='book':
        b['book_moves']=b.get('book_moves',0)+1
        return
    b['moves']+=1
    if numeric(elapsed):add(b,'elapsed',elapsed)
    for key in ('depth','seldepth','nodes','nps','time','hashfull','tbhits'):
        value=info.get(key)
        if numeric(value,maximum=1000 if key=='hashfull' else None):
            add(b,key,value/1000 if key=='time' else value/10 if key=='hashfull' else value)
        elif key in info:
            b['invalid_values']+=1
    nodes=info.get('nodes')
    if numeric(nodes) and numeric(elapsed) and elapsed>0:
        b['timed_nodes']+=nodes
        b['timed_seconds']+=elapsed
        b['timed_moves']+=1
    reported=info.get('time')
    if numeric(nodes) and numeric(reported) and reported>0:
        b['reported_nodes']+=nodes
        b['reported_seconds']+=reported/1000
        b['reported_moves']+=1
    if b['clocked']:
        remaining=json.loads(clocks or '{}').get(side,{}).get('remaining')
        if numeric(remaining,minimum=None):
            add(b,'remaining',remaining)
            b['low_clock']+=remaining<=1
            b['negative_clock']+=remaining<0
    b['cp_moves']+=numeric(info.get('cp'),minimum=None)
    b['mate_moves']+=numeric(info.get('mate'),minimum=None)
    wdl=info.get('wdl')
    b['wdl_moves']+=(isinstance(wdl,list) and len(wdl)==3
                     and all(numeric(v,maximum=1000) for v in wdl) and sum(wdl)==1000)


def merge(bucket,part):
    for key in SUM_FIELDS:
        if not bucket['clocked'] and key in ('negative_clock','low_clock'):continue
        bucket[key]+=part[key]
    if 'book_moves' in part:bucket['book_moves']=bucket.get('book_moves',0)+part['book_moves']
    for key,value in part['metrics'].items():
        if key=='remaining' and not bucket['clocked']:continue
        item=bucket['metrics'].get(key)
        if item is None:
            bucket['metrics'][key]=value.copy()
            continue
        item['sum']+=value['sum']
        item['count']+=value['count']
        item['min']=min(item['min'],value['min'])
        item['max']=max(item['max'],value['max'])


class Collector:
    def __init__(self,white):
        self.white=white
        self.parts={'white':blank(),'black':blank()}

    def move(self,row):
        side='white' if (row[0]%2==1)==self.white else 'black'
        observe(self.parts[side],side,row[4],row[6],row[5])

    def frame(self,plies):
        packed=json.dumps([SUMMARY_FORMAT,self.white,plies,self.parts],
                          separators=(',',':'),allow_nan=False).encode()
        return _frame(b'T',packed)


def boundary(f,start,end):
    if start==end:return start
    f.seek(start)
    header=f.read(HEADER.size)
    if len(header)!=HEADER.size:raise BadRecord('Truncated game data')
    version,kind,codec,n,length,crc=HEADER.unpack(header)
    if kind!=b'T':return start
    stop=start+HEADER.size+n+TRAILER.size
    if stop>end or version!=VERSION or n>65536 or length>65536:
        raise BadRecord('Invalid technical summary extent')
    return stop


def read(f,start,end,white,plies):
    stop=boundary(f,start,end)
    if stop==start:return None
    try:
        data=next(frames(f,start,stop,b'T'))
        version,turn,total,parts=json.loads(data)
        if version!=SUMMARY_FORMAT or turn!=white or total!=plies:return None
        if sum(parts[side]['moves']+parts[side].get('book_moves',0) for side in ('white','black'))!=plies:
            raise BadRecord('Technical summary move count mismatch')
        return parts
    except (ValueError,TypeError,KeyError,IndexError,StopIteration,RecursionError) as exc:
        raise BadRecord('Invalid technical summary') from exc
