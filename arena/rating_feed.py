"""Bounded, disposable acceleration for a live, unfiltered rating category.

The SQLite records are authoritative. Exact filters, cumulative history and
unfamiliar data always have the original full SQL path. A change to old evidence
invalidates the projection. With append-only play only the new results and the
affected opening pairs need to be revisited, even when the two legs finish
thousands of games apart. Never infer pairing from arrival order.
"""
from __future__ import annotations

import json
from pathlib import Path
import threading

from .rating_compute import compute_summary

MAX_ENTRIES=8192
MAX_LINKS=200000
MAX_APPEND=12000
MAX_CONDITIONS=8192
MIN_ROWS=15000
_LOCAL=threading.local()


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS rating_feed_epoch(
                  id INTEGER PRIMARY KEY CHECK(id=1), token BLOB NOT NULL)''')
    db.execute('INSERT OR IGNORE INTO rating_feed_epoch VALUES(1,randomblob(16))')
    # The normal result INSERT is append-only, so it needs no second write.
    # SQLite REPLACE can omit DELETE triggers. Check conflicts before INSERT.
    for key,op in (('remove','AFTER DELETE ON rc_games'),('edit','AFTER UPDATE ON rc_games'),
                   ('replace','''BEFORE INSERT ON rc_games WHEN NEW.rowid!=-1 OR EXISTS(
                      SELECT 1 FROM rc_games WHERE pool=NEW.pool AND gid=NEW.gid)''')):
        db.execute(f'''CREATE TRIGGER IF NOT EXISTS rating_feed_{key} {op}
            BEGIN UPDATE rating_feed_epoch SET token=randomblob(16); END''')


class Rebuild(Exception):
    pass


def clear():
    _LOCAL.current=None


def eligible(q):
    return (q.get('category')!='all' and q.get('failures','include')=='include'
            and q.get('before') is None and q.get('season') in (None,'')
            and not any(q.get(k) for k in ('tid','hardware','conditions','event')))


def checkpoint(db,q,cat):
    if not eligible(q):return None
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='rating_feed_epoch' AND type='table'").fetchone():
        return None
    token=db.execute('SELECT token FROM rating_feed_epoch WHERE id=1').fetchone()
    if not token:return None
    high=db.execute('SELECT max(rowid) FROM rc_games').fetchone()[0] or 0
    if high<MIN_ROWS:return None
    return (token[0],db.execute('PRAGMA schema_version').fetchone()[0],high)


def _mapping(db,pool,category,cpu_pair_conditions):
    # Re-evaluate source membership on every revision. This also accounts
    # for invalidated event stages, exclusions, and retained rating data.
    sources=frozenset(r[0] for r in db.execute('''SELECT s.tid FROM rc_sources s
                WHERE s.pool=? AND s.enabled=1 AND (s.retained=1 OR NOT EXISTS(
                SELECT 1 FROM event_children ec WHERE ec.tid=s.tid AND ec.valid=0))
                LIMIT ?''',(pool,MAX_ENTRIES+1)))
    if len(sources)>MAX_ENTRIES:raise Rebuild
    ids=[];cpu=[]
    for key,body in db.execute('SELECT id,body FROM rc_entries ORDER BY id LIMIT ?',(MAX_ENTRIES+1,)):
        if key is None or len(ids)==MAX_ENTRIES:raise Rebuild
        ids.append(key)
        cpu.append(compute_summary(json.loads(body))['kind']=='cpu')
    conditions={}
    for key,body in db.execute('SELECT id,body FROM rc_conditions LIMIT ?',(MAX_CONDITIONS+1,)):
        if len(conditions)==MAX_CONDITIONS:raise Rebuild
        conditions[key]=cpu_pair_conditions(body)
    return sources,ids,cpu,conditions


class Feed:
    def __init__(self,key,meta):
        self.key=key
        self.meta=meta
        self.sources,self.ids,self.cpu,self.conditions=meta
        self.index={k:i for i,k in enumerate(self.ids)}
        self.n=len(self.ids)
        self.high=0
        self.totals={}
        self.hist={}
        self.pairs=self.unpaired=0
        self.exclusions=dict(incomplete_pair_games=0,identity_mismatch_games=0,
                             incompatible_condition_games=0,compatible_update_pairs=0)

    def normalize(self,row):
        tid,number,leg,paired,white,black,result,conditions=row
        if tid not in self.sources or conditions not in self.conditions:
            return None
        if paired not in (0,1) or result not in ('1-0','0-1','1/2-1/2') or number is None:
            raise Rebuild
        if white not in self.index or black not in self.index:raise Rebuild
        a=self.index[white];b=self.index[black]
        score=1 if result=='1/2-1/2' else 2 if result=='1-0' else 0
        # Signed order is the same as ordering the original immutable entry IDs.
        return a,b,score,leg,conditions

    def add_result(self,item):
        a,b,score,_,_=item
        # Three integer buckets plus a bounded bit set of distinct opponents.
        v=self.totals.setdefault(a,[0,0,0,0])
        v[score]+=1;v[3]|=1<<b
        v=self.totals.setdefault(b,[0,0,0,0])
        v[2-score]+=1;v[3]|=1<<a

    def record(self,a,b,size,bucket,delta=1):
        key=((a*self.n+b)<<1)+(1 if size==5 else 0)
        bins=self.hist.get(key)
        # Observations from a published fit must stay stable even if a UI
        # request still holds that result while the next feed starts.
        values=list(bins) if bins else [0]*size
        values[bucket]+=delta
        if values[bucket]<0:raise Rebuild
        if not any(values):
            self.hist.pop(key,None)
        else:
            self.hist[key]=values
            if len(self.hist)>MAX_LINKS:raise Rebuild

    def single(self,item):
        a,b,s,_,_=item
        self.record(min(a,b),max(a,b),3,s if a<b else 2-s)
        self.unpaired+=1

    def group(self,items,delta=1):
        if not items:return
        if len(items)!=2:
            self.exclusions['incomplete_pair_games']+=len(items)*delta
            return
        a,b,p,x,c=items[0]
        j,k,q,y,d=items[1]
        if a==b or (a,b)!=(k,j) or (x,y) not in ((0,1),(1,0)):
            self.exclusions['identity_mismatch_games']+=2*delta
            return
        if c!=d:
            if not(self.cpu[a] and self.cpu[b] and self.conditions[c]==self.conditions[d]):
                self.exclusions['incompatible_condition_games']+=2*delta
                return
            self.exclusions['compatible_update_pairs']+=delta
        first_score=p+2-q
        self.record(min(a,b),max(a,b),5,first_score if a<b else 4-first_score,delta)
        self.pairs+=delta

    def full(self,db,pool,cat):
        cursor=db.execute('''SELECT tid,pair_no,leg,paired,white,black,result,conditions FROM rc_games
            INDEXED BY rc_games_category WHERE pool=? AND category=? ORDER BY tid,pair_no''',(pool,cat))
        cursor.row_factory=None
        group=None;items=[]
        for row in cursor:
            v=self.normalize(row)
            if v is None:continue
            self.add_result(v)
            if not row[3]:
                self.single(v)
                continue
            k=row[0],row[1]
            if group!=k:
                self.group(items)
                group=k;items=[]
            if len(items)>=8:raise Rebuild
            items.append(v)
        self.group(items)

    def append(self,db,pool,cat):
        # An indexed rowid range, not an OFFSET walk over the entire event.
        rows=db.execute('''SELECT tid,pair_no,leg,paired,white,black,result,conditions
            FROM rc_games NOT INDEXED WHERE rowid>? AND pool=? AND category=?''',(self.high,pool,cat))
        rows.row_factory=None
        touched=set()
        for row in rows:
            item=self.normalize(row)
            if item is None:continue
            self.add_result(item)
            if row[3]:touched.add((row[0],row[1]))
            else:self.single(item)
        for tid,pair_no in touched:
            cursor=db.execute('''SELECT rowid,tid,pair_no,leg,paired,white,black,result,conditions
                FROM rc_games WHERE pool=? AND category=? AND tid=? AND pair_no=? AND paired=1''',
                (pool,cat,tid,pair_no))
            old=[];new=[]
            for row in cursor:
                item=self.normalize(row[1:])
                if item is None:continue
                if len(new)>=8:raise Rebuild
                new.append(item)
                if row[0]<=self.high:old.append(item)
            self.group(old,-1)
            self.group(new)
        if any(x<0 for x in self.exclusions.values()) or self.pairs<0:raise Rebuild

    def result(self,db,pool,cat):
        from .rating_center_report import base_values
        stats={self.ids[k]:dict(id=self.ids[k],games=sum(v[:3]),wins=v[2],draws=v[1],
                                losses=v[0],opponents=v[3].bit_count())
               for k,v in sorted(self.totals.items())}
        exclusions=self.exclusions.copy()
        exclusions['excluded_games']=sum(v for k,v in exclusions.items() if k!='compatible_update_pairs')
        out=base_values(db,pool,cat,stats,self.pairs,self.unpaired,exclusions)
        remap=[out['index'].get(k) for k in self.ids]
        # Match the SQL reference order by (a,b,histogram size). Preserving
        # summation order keeps near-ties independent of engine finish order.
        rows=[]
        for k in sorted(self.hist):
            a,b=divmod(k>>1,self.n)
            rows.append((remap[a],remap[b],self.hist[k]))
        out['observations']=rows
        return out


def read(db,path,workspace,q,cat,stamp):
    if not stamp:return None
    from .rating_center_report import cpu_pair_conditions
    pool=q.get('pool','main')
    key=str(Path(path).resolve()),workspace,pool,cat,stamp[:2]
    last=getattr(_LOCAL,'current',None)
    clear()  # failure/cancellation can never publish a half-updated state
    try:
        meta=_mapping(db,pool,cat,cpu_pair_conditions)
        if last and last.key==key and last.meta==meta and 0<=stamp[2]-last.high<=MAX_APPEND:
            state=last
            if state.high!=stamp[2]:state.append(db,pool,cat)
        else:
            del last
            state=Feed(key,meta)
            state.full(db,pool,cat)
        state.high=stamp[2]
        result=state.result(db,pool,cat)
        _LOCAL.current=state
        return result
    except Rebuild:
        return None
