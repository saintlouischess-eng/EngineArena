"""Regression for a small later admission behind an unfinished large batch."""
from collections import Counter
from contextlib import closing
from copy import deepcopy

import pytest

from arena import rr_priority
from arena.store import Store
from arena.tournament_extend import extend, preview
from test_core import profile
from test_rr_replacement_fairness import EMPTY, LIMITS, _add, _play


def field(s, paired=True, order='balanced'):
    tid = s.create_tournament('admission', [profile(str(i)) for i in range(24)],
        {'format':'round_robin', 'cycles':1, 'paired':paired, 'schedule_order':order},
        backup=False)['id']
    _play(s, tid, 216)
    s.set_state(tid, 'paused')
    engines = [profile('group'+str(i)) for i in range(8)]
    v = preview(s, tid, engines)
    extend(s, tid, engines, v['expected'])
    _play(s, tid, 16)
    _add(s, tid, 'last')
    s.set_state(tid, 'running')
    return tid


@pytest.mark.parametrize('order', ['balanced','legacy','shuffle','matchup'])
@pytest.mark.parametrize('paired', [False,True])
def test_newcomer_gets_opening_turn_then_shares_by_entrant(tmp_path, order, paired):
    with closing(Store(tmp_path)) as s:
        tid = field(s, paired, order)
        # First group's target is 448/24. Its gap (16.67) exceeds
        # the last addition's 464/32 (14.5) despite that entrant having zero.
        legs = 2 if paired else 1
        games = _play(s, tid, legs+18)
        assert all(32 in (g['white'],g['black']) for g in games[:legs])
        if paired:
            a,b = games[:2]
            assert (a['white'],a['black']) == (b['black'],b['white'])
            assert a['pair_no']==b['pair_no'] and a['opening']==b['opening']
        assert Counter(i for g in games[legs:] for i in (g['white'],g['black']) if i>=24) == {
            i:2 for i in range(24,33)}


def test_restart_after_one_leg_returns_the_pending_color_and_shares(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=field(s)
        first=_play(s,tid,1)[0]
    with closing(Store(tmp_path)) as s:
        games=_play(s,tid,19)
        assert first['pair_no']==games[0]['pair_no']
        assert first['white']==games[0]['black']
        assert first['black']==games[0]['white']
        assert sum(32 in (g['white'],g['black']) for g in games[1:])==2
        assert all(a['pair_no']==b['pair_no'] and a['leg']==0 and b['leg']==1
                   for a,b in zip(games[1::2],games[2::2]))


def test_batch_rollback_and_preview_never_spend_credit(tmp_path, monkeypatch):
    with closing(Store(tmp_path)) as s:
        tid=field(s)
        _play(s,tid,6)
        before=deepcopy(s.rr_priority_credit)
        first=s.dispatch(tid,EMPTY,LIMITS,dry_run=True)
        assert first['game'] and s.rr_priority_credit==before
        count=s.one('select count(*) n from attempts')
        choose=rr_priority.choose
        def fail(*args,**kwargs):
            selected=choose(*args,**kwargs)
            assert selected['game'] and s.rr_priority_credit!=before
            raise RuntimeError('synthetic write interruption')
        with monkeypatch.context() as m:
            m.setattr(rr_priority,'choose',fail)
            with pytest.raises(RuntimeError,match='synthetic write'):
                s.dispatch(tid,EMPTY,LIMITS,reservations=3)
        assert s.rr_priority_credit==before and s.one('select count(*) n from attempts')==count
        assert s.dispatch(tid,EMPTY,LIMITS,dry_run=True)['game']==first['game']


def test_late_blocked_admission_yields_until_it_fits(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=field(s)
        _add(s,tid,'large',threads=12)
        _play(s,tid,6,forbidden=[33])
        result=s.dispatch(tid,EMPTY,LIMITS|{'cpu_budget':20})
        assert 33 in (result['game']['white'],result['game']['black'])


def test_starting_pair_counts_live_slots_with_batch_dispatch(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=field(s)
        selected=[]
        while len(selected)<16:
            batch=s.dispatch(tid, EMPTY, LIMITS|{'cpu_budget':16}, reservations=16-len(selected))
            assert batch['game']
            selected.extend([batch['game']]+[g for g,_,_ in batch['additional']])
        assert sum(32 in (g['white'],g['black']) for g in selected[:2])==2
        assert 1<=sum(32 in (g['white'],g['black']) for g in selected[2:])<=2
        assert sum(24<=i<32 for g in selected for i in (g['white'],g['black']))>=4
