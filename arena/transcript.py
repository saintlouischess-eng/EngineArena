"""Reversible grouping for verbose UCI search lines.

This is a byte-preserving storage transform, not a chess protocol parser.
Never convert strings to numbers, normalize whitespace or strip user text.
Like-sized prefixes share columns. All other lines remain literal, and all
lines retain their original sequence IDs and timestamps.
"""
from collections import Counter,defaultdict
import json
import struct

MAGIC=b'EAUL\x01'
HEADER=struct.Struct('<5sII')
MAX_LINES=12288
MAX_WIDTH=42
MIN_LINES=160
PREFIX='< info '
PV=' pv '


def pack(runs,n):
    if n<MIN_LINES or n>MAX_LINES:return None
    literal=[];tails=[];roster=[];kinds=bytearray();columns=defaultdict(list)
    for start,stamp,lines in runs:
        roster.append([start,stamp,len(lines)])
        for line in lines:
            if '\0' in line:return None
            if line.startswith(PREFIX) and not line.startswith('< info string '):
                prefix,sep,tail=line[len(PREFIX):].partition(PV)
                fields=prefix.split(' ',MAX_WIDTH)
                width=len(fields)
                if width<=MAX_WIDTH:
                    columns[width].append(fields)
                    kinds.append(width*2+bool(sep))
                    if sep:tails.append(tail)
                    continue
            kinds.append(0)
            literal.append(line)
    if len(kinds)!=n or len(literal)*2>n:return None
    meta=json.dumps(roster,separators=(',',':'),allow_nan=False).encode('ascii')
    blocks=[]
    if literal:blocks.append('\0'.join(literal))
    if tails:blocks.append('\0'.join(tails))
    for width in sorted(columns):
        blocks.extend('\0'.join(column) for column in zip(*columns[width],strict=True))
    return HEADER.pack(MAGIC,len(meta),n)+meta+bytes(kinds)+'\0'.join(blocks).encode('utf8')


def unpack(raw):
    if len(raw)<HEADER.size:raise ValueError('Short transcript')
    magic,length,n=HEADER.unpack_from(raw)
    start=HEADER.size+length
    if (magic!=MAGIC or not 0<n<=MAX_LINES or not 0<length<=1024*1024 or
            start+n>len(raw)):raise ValueError('Bad UCI block header')
    roster=json.loads(raw[HEADER.size:start])
    if not isinstance(roster,list) or not 0<len(roster)<=n:raise ValueError('Bad UCI runs')
    kinds=raw[start:start+n]
    counts=Counter(kinds)
    if counts[1] or max(counts)>MAX_WIDTH*2+1:raise ValueError('Invalid transcript width')
    n_tail=sum(v for key,v in counts.items() if key&1)
    literal=0;tail=counts[0];fields_needed=tail+n_tail
    offsets={}
    for width in range(1,MAX_WIDTH+1):
        count=counts[width*2]+counts[width*2+1]
        if count:offsets[width]=[fields_needed,count,0]
        fields_needed+=count*width
    fields=raw[start+n:].decode('utf8').split('\0',fields_needed)
    if len(fields)!=fields_needed:raise ValueError('Incomplete diagnostic fields')
    i=0
    for run in roster:
        if not isinstance(run,list) or len(run)!=3:raise ValueError('Bad UCI run')
        seq,stamp,size=run
        if type(seq) is not int or type(size) is not int or not 0<size<=n-i:
            raise ValueError('Invalid UCI line count')
        lines=[]
        for key in kinds[i:i+size]:
            if key==0:
                line=fields[literal];literal+=1
            else:
                width=key//2
                offset=offsets[width]
                base,count,r=offset
                line=PREFIX+' '.join(fields[base+r:base+count*width:count])
                offset[2]+=1
                if key&1:
                    line+=PV+fields[tail];tail+=1
            lines.append(line)
        i+=size
        run[2]=lines
    if i!=n:raise ValueError('Transcript lines missing')
    return roster
