"""CPU reservations, topology, shutdown and live revisions."""
from contextlib import closing
from types import SimpleNamespace
import os
import sys
import subprocess
import json
import time
from pathlib import Path

import psutil
import pytest
from arena.cpu_pool import CpuPool,assign,layout
from arena.store import Store
from arena.resources import game_cost
from test_core import profile


def pool(folder,cores=32,name='Sample'):
    return CpuPool(folder,name,[(i,) for i in range(cores)])


def config(p,**values):
    c=p.status()['policy']
    return p.configure(dict(enabled=bool(c['enabled']),reserve=c['reserve'],smt=bool(c['smt']),
        ordinary_pages=bool(c['ordinary_pages']),revision=c['revision'])|values)


def claim(p,aid,w=1,b=1,ponder=False):
    with p.turn(SimpleNamespace()) as t:
        return t.claim(aid,dict(threads=w),dict(threads=b),ponder,'Series',1)


def test_split(tmp_path):
    a=pool(tmp_path,name='Blitz');b=pool(tmp_path,name='Bullet')
    assert a.status()['policy']['reserve']==4
    for i in range(22):claim(a,str(i))
    for i in range(22,28):claim(b,str(i))
    assert len(b.status()['leases'])==28 and not a.status()['free']
    with pytest.raises(ValueError):claim(b,'more')
    for i in range(6):
        a.release(str(i));assert claim(b,str(i))['white']['cpus']==[i]
    assert sum(e['local']for e in b.status()['leases'])==12
    assert sum(e['local']for e in a.status()['leases'])==16
    b.release()
    assert len(a.status()['leases'])==16
    a.release()
    assert len(b.status()['free'])==28


@pytest.mark.parametrize('w,b,ponder,n',[(1,1,False,1),(1,1,True,2),(14,14,False,14),
    (14,14,True,28),(3,14,False,14),(3,14,True,17),(14,3,False,14),(14,3,True,17)])
def test_teams(tmp_path,w,b,ponder,n):
    p=pool(tmp_path)
    m=claim(p,'board',w,b,ponder)
    a=set(m['white']['cpus']);d=set(m['black']['cpus'])
    assert len(a)==w and len(d)==b and len(a|d)==n
    assert bool(a&d)!=ponder
    assert n==game_cost({'threads':w},{'threads':b},ponder)['threads']
    assert len(p.status()['free'])==28-n


def test_manual_and_smt(tmp_path):
    cores=[(0,1),(2,3),(4,5),(6,7)]
    p=CpuPool(tmp_path,cores=cores)
    assert p.status()['order']==[0,2,4]
    assert config(p,smt=True,reserve=0)['order']==[0,2,4,6,1,3,5,7]
    assert assign([0,1,2],{'threads':2},{'affinity':[0]},True)==([1,2],[0])
    assert assign([0,1,2],{'threads':2},{'affinity':[2]},False)==([2,0],[2])
    assert assign([0,1],{'affinity':[1]},{'affinity':[1]},True) is None
    assert assign([0,1],{'affinity':[0]},{'affinity':[1]},False)==([0],[1])
    assert assign([0,1],{'options':{'Threads':3}},{},False) is None
    with p.turn(SimpleNamespace()) as turn:turn.claim('s',{'affinity':[1]},{'affinity':[1]},False,'',1)
    assert 0 not in config(p,smt=False)['free']
    p.release()
    assert 0 in p.status()['free']


def test_policy_revision(tmp_path):
    a=pool(tmp_path,8);b=pool(tmp_path,8)
    assert len(a.status()['free'])==7
    old=b.status()['policy']
    config(a,reserve=0)
    with pytest.raises(ValueError):config(b,revision=old['revision'])
    first=claim(a,'full',8,8)
    assert not config(b,reserve=5)['free']
    assert a.status()['leases'][0]['placement']==first
    with pytest.raises(ValueError):config(a,enabled=False)
    with pytest.raises(ValueError):config(b,reserve=8)
    a.release()
    assert len(a.status()['free'])==3
    config(a,enabled=False)
    assert claim(b,'loose',8,8)=={}
    with pytest.raises(ValueError):config(a,enabled=True)
    b.release()


def test_rollback(tmp_path):
    p=pool(tmp_path,2);obj=SimpleNamespace()
    with pytest.raises(RuntimeError):
        with p.turn(obj) as t:
            t.claim('a',{},{},False,'',1)
            raise RuntimeError('aborted')
    assert obj.cpu_turn is None and not p.status()['leases']


@pytest.mark.parametrize('mode',['match','round_robin'])
@pytest.mark.parametrize('ponder',[False,True])
def test_no_claim_before_capacity(tmp_path,mode,ponder):
    x=pool(tmp_path/'shared',8);y=pool(tmp_path/'shared',8)
    claim(x,'full',7,7)
    with closing(Store(tmp_path/'work'))as s:
        s.cpu_pool=y
        tid=s.create_tournament('test',[profile('Alpha'),profile('Beta')],
            dict(format=mode,concurrency=4,cycles=6,ponder=ponder,paired=True),backup=False)['id']
        s.set_state(tid,'running');s.fill_queue(tid,12)
        def dispatch():
            a=(tid,dict(threads=0,memory_mb=0,gpu={}),dict(cpu_budget=8,memory_budget_mb=100000))
            if mode=='match':return s.dispatch_match(*a,4)[0]
            r=s.dispatch(*a,reservations=4)
            return [r['game'],*r['additional']] if r['game']else []
        assert not dispatch()
        assert not s.one('SELECT 1 FROM attempts')
        x.release()
        assert len(dispatch())==(3 if ponder else 4)
        assert s.one('SELECT count(*) n FROM attempts')['n']==len(y.status()['leases'])
        y.release()


@pytest.mark.skipif(os.name!='nt',reason='Windows job API')
def test_child_startup_and_job(tmp_path):
    from arena.windows_job import Job
    from arena.cpu_launch import restricted
    allowed=psutil.Process().cpu_affinity()
    if len(allowed)<2:pytest.skip('two CPUs needed')
    cpu=allowed[-1];j=Job([cpu])
    code="""import psutil,sys,subprocess,json
p=psutil.Process()
before=p.cpu_affinity()
try:p.cpu_affinity([int(sys.argv[1])])
except Exception:pass
after=p.cpu_affinity()
other=json.loads(subprocess.check_output([sys.executable,'-c','import psutil,json;print(json.dumps(psutil.Process().cpu_affinity()))']))
print(json.dumps([before,after,other]))"""
    try:
        p=restricted((sys.executable,'-c',code,str(allowed[0])),j,[cpu],creationflags=subprocess.CREATE_NO_WINDOW)
        out,err=p.communicate(timeout=15);assert p.returncode==0,err
        assert json.loads(out)==[[cpu],[cpu],[cpu]]
    finally:j.close()
    assert psutil.Process().cpu_affinity()==allowed


def test_process_death_releases_capacity(tmp_path):
    p=pool(tmp_path,1)
    code="""from arena.cpu_pool import CpuPool
from types import SimpleNamespace
import sys,os
p=CpuPool(sys.argv[1],cores=[(0,)])
with p.turn(SimpleNamespace()) as t:t.claim('lost',{},{},False,'',2)
os._exit(0)"""
    subprocess.run([sys.executable,'-c',code,str(tmp_path)],check=True,cwd=Path(__file__).resolve().parents[1])
    assert p.status()['free']==[0]


def test_readback_distinguishes_exited_narrowed_and_widened():
    from arena.cpu_pool import inspect_masks
    def process(running,cpus):
        return SimpleNamespace(is_running=lambda:running,cpu_affinity=lambda:cpus)
    monitored=[('first','white',process(True,[2]),[2,3]),
               ('first','black',process(True,[2,4]),[2,3]),
               ('later','white',process(False,[1]),[0])]
    assert inspect_masks(monitored)==[('first','white',[2],True),('first','black',[2,4],False)]


def test_ordinary_eight_cpu_capacity(tmp_path):
    shared=pool(tmp_path,8)
    for i in range(7):claim(shared,str(i))
    with pytest.raises(ValueError):claim(shared,'eight')
    config(shared,reserve=0)
    assert claim(shared,'eight')['white']['cpus']==[7]
    assert len(shared.status()['leases'])==8
    shared.release()


def test_admission_with_unavailable_manual_mask_keeps_clock_stopped(tmp_path):
    other=pool(tmp_path/'shared',8);local=pool(tmp_path/'shared',8)
    claim(other,'one')
    with closing(Store(tmp_path/'sample'))as store:
        store.cpu_pool=local
        tid=store.create_tournament('Pinned',[profile('left')|{'affinity':[0]},profile('right')],
            dict(format='match',paired=True,cycles=1,concurrency=1),backup=False)['id']
        store.set_state(tid,'running');store.fill_queue(tid,2)
        args=(tid,dict(threads=0,memory_mb=0,gpu={}),dict(cpu_budget=8,memory_budget_mb=10000),1)
        assert store.dispatch_match(*args)[0]==[]
        assert not store.one('SELECT 1 FROM attempts')
        other.release()
        game=store.dispatch_match(*args)[0][0][0]
        assert game['cpu_assignment']['white']['cpus']==game['cpu_assignment']['black']['cpus']==[0]
        local.release()
