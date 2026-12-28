from contextlib import closing
from datetime import datetime, timedelta
import os
import sqlite3
import threading
import time

import pytest

from arena import production as prod
from arena.store import Store
from arena.cpu_pool import CpuPool
from test_game_archive import create, play


def read(store, history, at=None):
    history.update(prod.observe(store,history.reset), at or time.time(),threading.Event())
    return history.total


def test_existing_games_no_view_restart_replay_and_removal(tmp_path):
    h=prod.History()
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        for _ in range(4):play(s,tid)
        assert read(s,h)==4
        assert not h.reset
        play(s,tid)
        assert read(s,h)==5
        gid,aid=s.db.execute('select id,official from games where official is not null limit 1').fetchone()
        with pytest.raises(ValueError),s.tx():
            s.db.execute('update games set invalid=1 where id=?',(gid,))
            raise ValueError()
        assert read(s,h)==5
        s.execute('update games set invalid=1 where id=?',(gid,))
        assert read(s,h)==4
        s.execute('update games set invalid=0 where id=?',(gid,))
        with s.tx():
            s.db.execute("insert into attempts(id,gid,seq,mode,started,ended,result,reason) values(?,?,99,'replay',?,?,?,?)",
                         ('new-result',gid,time.time()-86403,time.time()-86400,'1-0','checkmate'))
            s.db.execute("update games set official='new-result' where id=?",(gid,))
        assert read(s,h)==5
        assert h.hours[prod.calendar_hour(int((time.time()-86400)//60))]==1
        # Removing the old attempt first is legal in a whole tournament deletion.
        s.execute("delete from games where id=?",(gid,))
        assert read(s,h)==4
    with closing(Store(tmp_path)) as s:
        assert read(s,prod.History())==4


def test_snapshot_catches_racing_finish(tmp_path):
    h=prod.History()
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        play(s,tid)
        snap=prod.observe(s,True)
        play(s,tid)
        h.update(snap,time.time(),threading.Event())
        assert h.total==1
        assert read(s,h)==2


def body(n,active=1):
    return dict(cpus=active,running=active,total=n,last_day=n,last_hour=n,last_week=n,rate=12*active,state='running')


def test_calendar_clock_and_rate():
    dt=datetime(2026,12,27,13,30)
    def hour(d):return int(d.timestamp()//60)
    a={hour(dt.replace(minute=0)):5,hour(dt.replace(hour=8,minute=0)):3,hour(datetime(2026,12,26,13)):2}
    b={hour(datetime(2026,12,26,13)):9,hour(datetime(2026,12,1)):4,hour(datetime(2025,12,31)):6}
    x=prod.summarize([('A',body(10),a),('B',body(19,0),b)],dt.timestamp(),56)
    t=x['totals']
    assert t['today']==8 and t['yesterday']==11 and t['week']==8
    assert t['month']==t['year']==23 and t['total']==29
    assert t['forecast']==dict(day=288,week=2016,month=8640,year=105120,end_day=134,end_week=1862)
    assert x['best_day']==(11,'2026-12-26') and x['best_hour']==(11,int(datetime(2026,12,26,13).timestamp()))
    assert t['series'][-2:]==[11,8] and t['rate']==12
    assert sum(i['share'] for i in x['rows'])==pytest.approx(1)
    assert prod.summarize([('B',dict(body(1),rate=None),b)],dt.timestamp(),None)['totals']['forecast'] is None


def test_rolling_windows_and_backfill():
    now=int(time.time()//60)
    h=prod.History()
    d={now-i:1 for i in [0,59,60,1439,1440,10079,10080,10081]}
    values=h.update((8,d,None,{},[]),now*60,threading.Event())
    assert values==dict(last_hour=2,last_day=4,last_week=6)
    assert h.update((10,{now:2},None,{},[]),now*60+59,threading.Event())==values
    assert h.update((10,{},None,{},[]),(now+1)*60,threading.Event())['last_hour']==4


def test_three_workers_stale_duplicate_and_rejoin(tmp_path,monkeypatch):
    at=time.time()
    def join(name,key):
        pool=CpuPool(folder=tmp_path,name=name,cores=[[0],[1]])
        return prod.Exchange(pool,key)
    def tick(x,n,stamp=at):
        h=prod.History()
        h.update((n,{int(at//60):n},None,{},[]),stamp,threading.Event())
        h.rebuilt=True
        return x.publish(h,body(n),stamp,50)
    a,b,c=join('A','first'),join('B','second'),join('C','third')
    tick(a,1);tick(b,2)
    assert tick(c,3)['totals']['today']==6
    clone=join('A','first')
    z=tick(clone,1)
    assert z['duplicates']==1 and z['totals']['today']==6
    clone.close();b.close()
    assert tick(a,1)['totals']['today']==4
    b=join('B','second')
    assert tick(b,2)['totals']['today']==6
    assert tick(a,1,at+prod.STALE+2)['totals']['today']==1
    for x in (a,b,c):x.close()



def test_week_and_year_boundary():
    stamp=datetime(2027,1,1,1,0).timestamp()
    def hour(d):return int(d.timestamp()//60)
    sample={hour(datetime(2026,12,26,12)):12,hour(datetime(2026,12,31,23)):21,hour(datetime(2027,1,1)):9}
    x=prod.summarize([('Main',body(42,0),sample)],stamp,0)
    assert x['week_start']=='2026-12-27'
    t=x['totals']
    assert t['week']==30 and t['month']==t['year']==t['today']==9
    assert t['total']==42 and t['forecast']['week']==0 and t['forecast']['end_day']==9
    assert t['efficiency'] is None


def test_crashed_worker_is_removed(tmp_path,monkeypatch):
    now=time.time()
    def writer(k):
        return prod.Exchange(CpuPool(folder=tmp_path,name=k,cores=[[0]]),k)
    a,b=writer('a'),writer('b')
    a.pid=4000001
    monkeypatch.setattr(prod,'alive',lambda pid,born:True)
    a.publish(prod.History(),body(0),now,0)
    monkeypatch.setattr(prod,'alive',lambda pid,born:pid!=4000001)
    assert len(b.publish(prod.History(),body(0),now,0)['rows'])==1
    with closing(b.connect()) as db:
        assert db.execute('select count(*) from feeds').fetchone()[0]==1
    b.close()


def test_split_forecast_excludes_draining(tmp_path):
    from types import SimpleNamespace
    store=SimpleNamespace(workspace_identity='one')
    x=prod.Production(SimpleNamespace(store=store),None,CpuPool(folder=tmp_path,name='Test',cores=[[0]]))
    def measure(rates,states,live):
        return x.process((0,{},None,rates,states,set()),live)['totals']
    try:
        rate=measure({'a':120,'b':80},['running','running'],[('a',1),('a',1),('b',2)])
        assert rate['rate']==200 and rate['cpus']==4 and rate['efficiency']==50
        assert rate['forecast']['week']==33600 and rate['forecast']['year']==1752000
        rate=measure({'a':120},['running','draining'],[('a',1),('b',1)])
        assert rate['rate']==120 and rate['running']==2
        assert measure({'a':None},['running'],[('a',1)])['forecast'] is None
        assert measure({},['paused'],[])['rate']==0
    finally:
        x.exchange.close()

