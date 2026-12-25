"""Per-user CPU reservations shared by desktop workspaces.

The small sidecar contains no paths, moves, rating identities or UCI options.
The tournament database actor holds the allocation turn only while it selects
and claims games. The OS job enforces the resulting immutable CPU set.
"""
from contextlib import contextmanager
from functools import wraps
import ctypes
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

import psutil

from .resources import thread_count


def coordinated(fn):
    """Reserve inside the same dispatch pass as the tournament claim."""
    @wraps(fn)
    def call(store,*args,**kwargs):
        pool=getattr(store,'cpu_pool',None)
        if pool is None:return fn(store,*args,**kwargs)
        with pool.turn(store):
            return fn(store,*args,**kwargs)
    return call


def topology():
    """One tuple per physical core. Logical numbers are Windows group-relative."""
    process=psutil.Process()
    allowed=set(process.cpu_affinity())
    if os.name!='nt':
        return [(i,) for i in sorted(allowed)]
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    if k.GetActiveProcessorGroupCount()!=1 or ctypes.sizeof(ctypes.c_void_p)!=8:
        return []
    import struct
    size=ctypes.c_ulong()
    fn=k.GetLogicalProcessorInformationEx
    fn(0,None,ctypes.byref(size))
    if not size.value:raise ctypes.WinError(ctypes.get_last_error())
    buf=ctypes.create_string_buffer(size.value)
    if not fn(0,buf,ctypes.byref(size)):raise ctypes.WinError(ctypes.get_last_error())
    offset=0;cores=[]
    while offset<size.value:
        kind,n=struct.unpack_from('<II',buf,offset)
        if kind!=0 or n<48 or offset+n>size.value:raise ValueError('Invalid CPU topology')
        mask=struct.unpack_from('<Q',buf,offset+32)[0]
        ids=tuple(i for i in range(64) if i in allowed and mask & (1<<i))
        if ids:cores.append(ids)
        offset+=n
    if {i for group in cores for i in group}!=allowed:
        raise ValueError('Could not map available processors to physical cores')
    return sorted(cores)


def layout(cores,reserve,smt):
    # Keep entire physical cores out of the engine pool for OS headroom.
    usable=cores[:len(cores)-reserve]
    return [g[i] for i in range(max(map(len,usable),default=0)) for g in usable if i<len(g) and (smt or not i)]


def assign(free,white,black,ponder):
    """Choose two constrained subsets without ever shrinking a requested team."""
    a,b=thread_count(white),thread_count(black)
    if len(free)<(a+b if ponder else max(a,b)):return None
    def options(p):
        ids=p.get('affinity')
        return [i for i in free if not ids or i in ids]
    w=options(white);z=options(black)
    if len(w)<a or len(z)<b:return None
    common=[i for i in w if i in z]
    if ponder:
        left=[i for i in w if i not in z]+common
        first=left[:a];second=[i for i in z if i not in first][:b]
        if len(second)<b:return None
    else:
        first=(common+[i for i in w if i not in common])[:a]
        second=(common+[i for i in z if i not in common])[:b]
    return first,second


def alive(pid,created):
    try:
        return abs(psutil.Process(pid).create_time()-created)<.001
    except psutil.NoSuchProcess:return False
    except (psutil.AccessDenied,OSError):return True


def inspect_masks(watched):
    """Read Windows masks off the chess clock loop. Exits aren't violations."""
    checks=[]
    for aid,side,process,allowed in watched:
        try:
            if not process.is_running():continue
            mask=process.cpu_affinity()
            if process.is_running():
                checks.append((aid,side,sorted(mask),set(mask)<=set(allowed)))
        except (psutil.Error,OSError):pass
    return checks


class Turn:
    def __init__(self,pool,db,config,occupied):
        self.pool=pool;self.db=db;self.config=config
        self.busy={c for row in occupied for c in json.loads(row['mask'])}
        self.order=layout(pool.cores,config['reserve'],config['smt'])
        if not config['smt']:
            for core in pool.cores:
                if self.busy.intersection(core):self.busy.update(core)
        self.free=[i for i in self.order if i not in self.busy]
        self.blocked=False
        self.reason=''

    def choose(self,w,b,ponder):
        if not self.config['enabled']:return ([],[])
        masks=assign(self.free,w,b,ponder)
        if not masks:
            self.blocked=True
            self.reason=('Waiting for shared CPUs' if assign(self.order,w,b,ponder) else
                         'CPU pool too small or incompatible with engine affinity')
        return masks

    def claim(self,aid,w,b,ponder,title,number):
        masks=self.choose(w,b,ponder)
        if not masks:raise ValueError('CPU reservation changed during admission')
        selected=set(masks[0])|set(masks[1])
        self.free=[i for i in self.free if i not in selected]
        placement={s:dict(cpus=list(values),ordinary_pages=bool(self.config['ordinary_pages']))
                   for s,values in zip(('white','black'),masks)}
        self.db.execute('INSERT INTO leases VALUES(?,?,?,?,?,?,?,?,?,?)',
           (aid,self.pool.owner,self.pool.pid,self.pool.created,self.pool.name,title[:96],number,
            json.dumps(sorted(selected)),json.dumps(placement),int(ponder)))
        return placement if self.config['enabled'] else {}


class CpuPool:
    def __init__(self,folder=None,name='',cores=None):
        self.owner=uuid.uuid4().hex;self.pid=os.getpid();self.created=psutil.Process().create_time()
        self.name=name or 'Workspace'
        self.cores=topology() if cores is None else cores
        path=Path(folder) if folder else Path(os.environ['LOCALAPPDATA'])/'EngineArena'/'SharedCPU'
        path.mkdir(parents=True,exist_ok=True)
        self.path=path/'leases-v1.sqlite3'
        self.wait=''
        with self.connection() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('''CREATE TABLE IF NOT EXISTS leases(aid TEXT PRIMARY KEY, owner TEXT,pid INTEGER,created REAL,
                       workspace TEXT,title TEXT,number INTEGER,mask TEXT,placement TEXT,ponder INTEGER)''')
            db.execute('''CREATE TABLE IF NOT EXISTS policy(id INTEGER PRIMARY KEY,revision INTEGER,enabled INTEGER,
                       reserve INTEGER,smt INTEGER,ordinary_pages INTEGER)''')
            db.execute('INSERT OR IGNORE INTO policy VALUES(1,0,?,?,0,0)',
                       (int(bool(self.cores)),max(int(len(self.cores)>=4),min(4,len(self.cores)//8))))

    @contextmanager
    def connection(self):
        db=sqlite3.connect(self.path,timeout=4,isolation_level=None)
        db.row_factory=sqlite3.Row
        try:
            db.execute('PRAGMA synchronous=NORMAL')
            yield db
        finally:db.close()

    @contextmanager
    def transaction(self):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            for pid,created in db.execute('SELECT DISTINCT pid,created FROM leases WHERE owner<>?',(self.owner,)).fetchall():
                if not alive(pid,created):
                    db.execute('DELETE FROM leases WHERE pid=? AND created=?',(pid,created))
            config=dict(db.execute('SELECT * FROM policy WHERE id=1').fetchone())
            occupied=list(db.execute('SELECT * FROM leases ORDER BY rowid'))
            yield db,config,occupied
            db.commit()

    def configure(self,body):
        if any(type(body.get(n)) is not bool for n in ('enabled','smt','ordinary_pages')):
            raise ValueError('Choose CPU enforcement, SMT and memory policy')
        reserve=body.get('reserve')
        if type(reserve)is not int or not 0<=reserve<max(1,len(self.cores)):
            raise ValueError('Leave at least one available physical core')
        if body['enabled'] and not self.cores:raise ValueError('This release requires one Windows processor group')
        with self.transaction() as (db,c,rows):
            if body.get('revision')!=c['revision']:raise ValueError('CPU settings changed in another workspace. Reopen CPU allocation.')
            if rows and (body['enabled']!=c['enabled'] or body['ordinary_pages']!=c['ordinary_pages']):
                raise ValueError('Drain all workspaces before changing enforcement or memory mode')
            db.execute('UPDATE policy SET enabled=?,reserve=?,smt=?,ordinary_pages=?,revision=revision+1 WHERE id=1',
                       (body['enabled'],reserve,body['smt'],body['ordinary_pages']))
        return self.status()

    def status(self):
        with self.transaction() as (db,c,rows):
            turn=Turn(self,db,c,rows)
            leases=[dict(local=r['owner']==self.owner,workspace=r['workspace'],title=r['title'],
                         number=r['number'],ponder=bool(r['ponder']),placement=json.loads(r['placement'])) for r in rows]
            return dict(policy=c,available=bool(self.cores),physical=len(self.cores),
                        logical=sum(map(len,self.cores)),cpus=sorted(i for g in self.cores for i in g),
                        order=turn.order,free=turn.free,
                        wait=self.wait,leases=leases)

    @contextmanager
    def turn(self,store):
        with self.transaction() as (db,c,rows):
            current=Turn(self,db,c,rows)
            store.cpu_turn=current
            try:yield current
            finally:
                store.cpu_turn=None
                self.wait=current.reason if current else ''

    def auxiliary(self,aid,p):
        with self.transaction() as (db,c,rows):
            turn=Turn(self,db,c,rows)
            return turn.claim(aid,p,p,False,'Single engine',0).get('white')

    def release(self,aid=None):
        with self.connection() as db:
            if aid is None:db.execute('DELETE FROM leases WHERE owner=?',(self.owner,))
            else:db.execute('DELETE FROM leases WHERE owner=? AND aid=?',(self.owner,aid))
