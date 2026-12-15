"""Priority is descriptive, partial pairs do not create comparison evidence."""
from contextlib import closing
import sqlite3

import pytest

from arena.field_health import report
from arena import rr_roster
from arena.store import Store
from arena.tournament_extend import preview,extend
from test_core import profile


def setup(s,paired=True,people=4,fmt='round_robin'):
    t=s.create_tournament('Field', [profile(str(i)) for i in range(people)],
           {'format':fmt,'cycles':1,'paired':paired},backup=False)
    tid=t['id']
    s.set_state(tid,'running')
    s.fill_queue(tid,64)
    return t


def play(s,t,n):
    for _ in range(n):
        s.fill_queue(t['id'],32)
        g=s.claim(t['id'])
        s.finish(g['aid'],'1/2-1/2','fixture')


@pytest.mark.parametrize('paired',[True,False])
def test_edge_coverage_and_components(tmp_path,paired):
    with closing(Store(tmp_path)) as s:
        t=setup(s,paired);tid=t['id']
        empty=report(s.path,tid)
        assert empty['active']==4 and empty['matchups']==6 and empty['components']==4
        assert empty['isolated']==4
        g=s.claim(tid)
        s.finish(g['aid'],'0-1','timeout')
        r=report(s.path,tid)
        assert r['official']==r['faults']==r['fault_attempts']==1
        assert r['played_links']==1
        assert r['complete_links']==(0 if paired else 1)
        assert r['components']==(4 if paired else 3)
        assert r['unmatched']==(1 if paired else None)
        assert r['problems']==[{'slot':g['white'],'name':str(g['white']),'reason':'timeout','official':1,'attempts':1,'withdrawn':False}]
        play(s,t,t['total']-1)
        old=s.db.total_changes
        r=report(s.path,tid,{'limit':2,'offset':2})
        assert r['components']==1 and r['largest_group']==4
        assert r['complete_links']==r['matchups']==6
        assert len(r['matrix']['slots'])==2 and len(r['matrix']['links'])==1
        assert r['opponents_range']==[3,3,3]
        assert r['pairs']==(6 if paired else None)
        assert old==s.db.total_changes
        assert all(v['group_size']==4 and v['opponents']==3 for v in r['entries'])
        assert sum(p['wins']+p['draws']+p['losses'] for p in r['entries'])==t['total']*2
        assert all('path' not in p for p in r['entries'])
        with pytest.raises(ValueError):report(s.path,tid,{'limit':33})


def test_historical_failure_after_replacement_and_diagnostic(tmp_path):
    with closing(Store(tmp_path)) as s:
        t=setup(s);tid=t['id']
        g=s.claim(tid);s.finish(g['aid'],'0-1','crash')
        play(s,t,1)
        s.set_state(tid,'paused')
        s.requeue(tid,[g['id']],mode='replacement')
        s.set_state(tid,'running')
        play(s,t,1)
        s.set_state(tid,'paused')
        s.requeue(tid,[g['id']],mode='diagnostic')
        s.set_state(tid,'running')
        other=s.claim(tid)
        assert other['id']==g['id']
        s.finish(other['aid'],'1-0','timeout')
        r=report(s.path,tid)
        assert r['faults']==0 and r['fault_attempts']==1
        assert r['official']==2 and r['complete_links']==1
        assert r['problems'][0]['reason']=='crash'
        assert len(r['problems'])==1


@pytest.mark.parametrize('mode',['balanced','catch_up','after_existing'])
def test_priority_target_and_withdrawals(tmp_path,mode):
    with closing(Store(tmp_path)) as s:
        t=setup(s);tid=t['id']
        play(s,t,8)
        s.set_state(tid,'paused')
        additions=[profile('Fifth')]
        plan=preview(s,tid,additions,mode)
        extend(s,tid,additions,plan['expected'],mode)
        get=lambda:report(s.path,tid)
        before=get()
        entrant=lambda r:next(x for x in r['entries'] if x['name']=='Fifth')
        assert entrant(before)['admission']==mode
        if mode=='catch_up':
            assert before['catching_up']==1
            assert entrant(before)['parity']==4 and entrant(before)['shortfall']==4
            s.set_state(tid,'running')
            g=s.dispatch(tid,{'threads':0,'memory_mb':0,'gpu':{}},{'cpu_budget':4,'memory_budget_mb':8192,'gpu_limits':{}},None,limit=12)['game']
            assert 4 in (g['white'],g['black'])
            active=entrant(get())
            assert active['running']==1 and active['parity']==4.25
            assert active['shortfall']==4
            s.finish(g['aid'],'1-0','fixture')
            s.set_state(tid,'paused')
        else:
            assert before['catching_up']==0 and entrant(before)['parity'] is None
        count=get()['official']
        v=rr_roster.preview(s,tid,[0])
        rr_roster.change(s,tid,[0],[],v['expected'])
        after=get()
        assert after['active']==4 and after['retained']==1
        assert after['official']==count
        assert after['matchups']==6
        assert all(0 not in row[:2] for row in after['matrix']['links'])
        assert not any(r['slot']==0 for r in after['entries'])


def test_selfplay_never_forms_an_opponent_link(tmp_path):
    with closing(Store(tmp_path)) as s:
        t=setup(s,True,1,'self_play');play(s,t,2)
        r=report(s.path,t['id'])
        assert r['official']==2 and r['pairs']==1
        assert r['matchups']==r['complete_links']==0 and r['unmatched']==0
