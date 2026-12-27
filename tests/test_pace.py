"""Pace must belong to the worker, not the view requesting standings."""
from contextlib import closing
import time
import pytest
from arena import activity, pace
from arena.store import Store
from arena.standings import read_snapshot
from arena.progress import Progress
from test_game_archive import create, play


def tick(s,tid,stamp,running=True):
    s.activity_due=0
    activity.observe(s,{tid} if running else set(),stamp)


def view(s,tid,live=1):
    # Each query uses a new reader and new presentation object.
    snapshot=read_snapshot(s.path,tid,compact=True)
    return Progress().observe(snapshot,live)


def test_no_ui_and_restart(tmp_path):
    now=time.time()
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        tick(s,tid,now)
        for k in range(1,7):
            play(s,tid)
            tick(s,tid,now+k*30)
        p=view(s,tid)
        assert p['games_per_hour']==120 and p['daily_games']==2880
        assert p['eta_seconds']==18*30
        assert p['finish_at']==pytest.approx(time.time()+540,abs=3,rel=0)
        assert view(s,tid)['pace']==p['pace']
        s.set_state(tid,'paused')
        tick(s,tid,now+180,False)
        assert view(s,tid,0)['eta_seconds'] is None
    with closing(Store(tmp_path)) as s:
        assert view(s,tid,0)['pace']['forecast']==p['pace']['forecast']
        s.set_state(tid,'running')
        tick(s,tid,now+100000)
        assert view(s,tid)['games_per_hour']==120
        tick(s,tid,now+200000)
        assert view(s,tid)['games_per_hour']==120
        tick(s,tid,now-200)
        assert view(s,tid)['games_per_hour']==120
        assert view(s,tid)['remaining_games']==18


def test_changed_capacity_and_schedule(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        tick(s,tid,1000)
        play(s,tid);play(s,tid)
        tick(s,tid,1060)
        assert view(s,tid)['games_per_hour']==120
        s.set_concurrency(tid,3)
        assert view(s,tid)['eta_seconds'] is None
        tick(s,tid,1070)
        play(s,tid);play(s,tid);play(s,tid)
        tick(s,tid,1130)
        p=view(s,tid)
        assert p['games_per_hour']==180
        assert p['pace']['windows']['600']['games']==5
        assert p['eta_seconds']==19*20
        # A roster revision changes the denominator, never the observed pace.
        t=read_snapshot(s.path,tid,compact=True)
        r=Progress().observe(t|{'total':1000005},1)
        assert r['eta_seconds']==20*1000000
        assert r['games_per_hour']==p['games_per_hour']
        s.set_concurrency(tid,3,17)
        assert view(s,tid)['status']=='collecting'


def test_bounded_windows_and_isolation(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        t=s.runtime_tournament(tid)
        other=create(s,name='Different event')
        with s.tx():
            for k in range(9001):
                s.db.execute("INSERT OR REPLACE INTO game_counts VALUES(?, 'completed',0,1,?)",(tid,1000000+k))
                pace.sample(s,tid,'a',100+k*10,True)
        p=pace.history(s,t)
        assert s.db.execute('select count(*) from pace_samples').fetchone()[0]==8641
        assert not pace.history(s,s.runtime_tournament(other))
        for key,window in p['windows'].items():
            assert window==dict(seconds=int(key),games=int(key)//10,rate=360)
        assert p['forecast']['seconds']==10800
        # A new worker must not bridge even a brief unobserved interval.
        with s.tx():
            pace.sample(s,tid,'b',90130,True)
        assert pace.history(s,t)['forecast']==p['forecast']


def test_idle_and_paused_time(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        tick(s,tid,100)
        play(s,tid);play(s,tid)
        tick(s,tid,120)
        tick(s,tid,130,False)
        for i in range(140,5000,10):
            tick(s,tid,i,False)
        tick(s,tid,5000)
        assert view(s,tid)['pace']['forecast']['seconds']==30
        assert view(s,tid)['games_per_hour']==240
        s.set_state(tid,'draining')
        assert view(s,tid)['status']=='draining'

def test_between_game_samples(tmp_path,monkeypatch):
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        for i in range(1,5):
            # Every single timer tick falls between games.
            start=1000+(i-1)*10
            monkeypatch.setattr('arena.store.now',lambda:start+0.1)
            play(s,tid);play(s,tid)
            tick(s,tid,start+10,False)
        p=view(s,tid)
        assert p['pace']['forecast']['games']==8
        assert p['pace']['forecast']['seconds']==pytest.approx(39.6)
        assert p['games_per_hour']==pytest.approx(8*3600/39.6)
