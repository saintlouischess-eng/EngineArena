import contextlib
import json

import chess
import pytest

from arena import opening_controls as controls, opening_history as history
from arena.store import Store
from arena.tournament_diagnostics import diagnose
from arena.tournament_report import render


def position(line):
    b=chess.Board()
    for u in line.split():b.push_uci(u)
    return dict(fen=b.fen(),start_fen=chess.STARTING_FEN,moves=line.split(),name='Private opening')


A=position('e2e4')
B=position('d2d4')
C=position('c2c4')
players=[dict(name='Private person '+i,path='C:/Users/Private person/engine.exe',threads=1,hash=16,
              sha256=i*64,args=['secret-token']) for i in ('a','b')]


def new(s,books=None,**over):
    t=s.create_tournament('Private workspace',players,
        dict(format='match',cycles=3,paired=True,concurrency=1,opening_policy='pair')|over,
        books,backup=False)
    resume(s,t['id'])
    return t['id']


def resume(s,tid):
    s.set_state(tid,'running')
    s.fill_queue(tid,16)


def play(s,tid):
    g=s.claim(tid)
    assert g
    s.finish(g['aid'],'1/2-1/2','fixture')
    return g['opening']['fen']


def halt(s,tid):
    with pytest.raises(history.Blocked)as e:s.claim(tid)
    x=e.value
    s.queue_call('block',tid,str(x),x.detail)
    s.set_state(tid,'paused')
    return diagnose(s.path,tid,dict(reserve=0))


def approval(report,action='once',**args):
    return dict(action=action,ticket=(report['pair']or{}).get('ticket'),revision=report['revision'],confirmed=True,**args)


@pytest.fixture
def store(tmp_path):
    with contextlib.closing(Store(tmp_path,strict_openings=True)) as s:yield s


def test_once_persists_across_restart_and_does_not_release_next_pair(tmp_path):
    with contextlib.closing(Store(tmp_path,strict_openings=True))as s:
        tid=new(s)
        play(s,tid);play(s,tid)
        info=halt(s,tid)
        assert info['pair']['pair']==2 and info['support']['code']=='fixed'
        assert info['can_change'] and info['support']['official']==2
        approval1=approval(info)
        s.opening_decision(tid,approval1)
        with pytest.raises(ValueError):s.opening_decision(tid,approval1)
        resume(s,tid);assert play(s,tid)==chess.STARTING_FEN
        s.set_state(tid,'paused')
    with contextlib.closing(Store(tmp_path,strict_openings=True))as s:
        resume(s,tid);assert play(s,tid)==chess.STARTING_FEN
        info=halt(s,tid)
        assert info['pair']['pair']==3 and info['support']['exceptions_used']==1
        assert info['support']['official']==4 and s.opening_history_status()['reserved']==1
        assert 'Opening protection' in render(s.path,tid,technical=False)


def test_warn_and_strict_fallback(store):
    s=store;first=new(s,[A]);play(s,first);play(s,first)
    tid=new(s,[A,B],opening_protection='warn')
    info=halt(s,tid)
    assert info['support']['code']=='repeat'
    s.opening_decision(tid,approval(info,'mode',mode='strict'))
    resume(s,tid)
    assert play(s,tid)==play(s,tid)==B['fen']
    assert halt(s,tid)['support']['code']=='exhausted'


def test_disabled_is_local_and_keeps_strict_history(store):
    s=store;tid=new(s,[A],opening_protection='disabled')
    for i in range(6):assert play(s,tid)==A['fen']
    assert s.opening_history_status()['reserved']==1
    assert controls.audit_summary(s,tid,s.tournament(tid)['settings'])['disabled']==2
    assert controls.audit_summary(s,tid,s.tournament(tid)['settings'])['ranges']==[['disabled','fixed','2–3']]
    assert halt(s,new(s,[A]))['support']['code']=='fixed'


def test_supply_only_unstarted_and_preserve_result_and_openings(store):
    s=store;tid=new(s,[A])
    first=play(s,tid);play(s,tid)
    info=halt(s,tid)
    hold=controls.blocked(s,s.runtime_tournament(tid))
    with pytest.raises(ValueError):controls.available_spares(s,tid,hold,False,[A])
    additions=controls.available_spares(s,tid,hold,False,[A,B,C])
    result=s.opening_decision(tid,approval(info,'supply'),additions)
    assert result['added']==2
    resume(s,tid)
    assert play(s,tid)==play(s,tid)==B['fen']
    assert play(s,tid)==play(s,tid)==C['fen']
    assert first==json.loads(s.one('select opening from games where number=0')['opening'])['fen']
    assert len(s.tournament(tid)['settings']['openings'])==1
    assert s.snapshot(tid)['official_games']==6
    from arena.reports import opening_report
    groups=opening_report(s.path,tid)['openings']
    assert [(r['opening_index'],r['games']) for r in groups]==[(0,2),(1,2),(2,2)]


def test_no_override_on_stale_input_or_saving_failure(store):
    s=store;tid=new(s,[A]);play(s,tid);play(s,tid)
    info=halt(s,tid);approval1=approval(info)
    for kw in [dict(confirmed=False),dict(revision=33),dict(ticket='wrong'),dict(action='all')]:
        with pytest.raises(ValueError):s.opening_decision(tid,approval1|kw)
    s.failure='write failure'
    with pytest.raises(ValueError):s.opening_decision(tid,approval1)
    s.failure=''
    resume(s,tid)
    with pytest.raises(ValueError):s.opening_decision(tid,approval1)
    assert halt(s,tid)['pair']['ticket']!=approval1['ticket']
    assert not s.one('select 1 from opening_exceptions')


def test_support_report_has_only_safe_values(store):
    s=store;tid=new(s,[A],cpu_budget=1,memory_budget_mb=1)
    s.set_state(tid,'paused')
    s.db.execute("INSERT INTO engine_failures VALUES(?,?,?,3,2)",(tid,0,'crash'))
    d=diagnose(s.path,tid,dict(reserve=0,waiting='private info',error='Personal error'),True)
    assert d['support']['official_failures']==2 and d['support']['failure_attempts']['crash']==3
    assert d['support']['engine_files']['faults']==2 and d['support']['database_quick_check']
    assert d['support']['over_budget'] and not d['can_change']
    buf=json.dumps(d['support'])
    for text in ('Private','C:/',tid,'secret-token','Personal','private info','engine.exe','a'*64):
        assert text not in buf


def test_missing_history_and_single_unpaired(store):
    s=store;tid=new(s,[A],paired=False)
    cfg=s.runtime_tournament(tid)['settings']
    match=history.scope([history.build(p) for p in players],[cfg['time_control']]*2,False)
    s.db.execute('insert into opening_gaps values(?,?,?,?)',('old',match,b'x',0))
    info=halt(s,tid);assert info['support']['code']=='missing'
    s.opening_decision(tid,approval(info));resume(s,tid)
    assert play(s,tid)==A['fen']
    assert halt(s,tid)['support']['code']=='missing'
    assert s.opening_history_status()['unresolved']==1


def test_unknown_protection_rejected(store):
    with pytest.raises(ValueError):new(store,opening_protection='unprotected')


def test_staged_control_privacy():
    from arena.tournament_diagnostics import support_clock
    d=support_clock(dict(kind='staged',stages=[dict(seconds=60,moves=20,description='private path')]))
    assert 'private' not in json.dumps(d)


def test_disabled_to_strict_keeps_return_and_next_pair_blocks(store):
    s=store;tid=new(s,[A],opening_protection='disabled')
    play(s,tid);play(s,tid);play(s,tid)
    s.set_state(tid,'paused')
    state=diagnose(s.path,tid,dict(reserve=0))
    s.opening_decision(tid,approval(state,'mode',mode='strict'))
    resume(s,tid)
    assert play(s,tid)==A['fen']
    assert halt(s,tid)['support']['official']==4


def test_rollback_does_not_consume_permission(store):
    s=store;tid=new(s,[A]);play(s,tid);play(s,tid)
    info=halt(s,tid)
    s.opening_decision(tid,approval(info))
    resume(s,tid)
    with pytest.raises(RuntimeError,match='rollback'):
        with s.tx():
            row=s.one("SELECT * FROM games WHERE tid=? AND state='pending' ORDER BY number LIMIT 1",(tid,))
            s._claim_row(row,json.loads(row['opening']))
            raise RuntimeError('rollback')
    assert s.one('SELECT owner FROM opening_exceptions')['owner'] is None
    assert play(s,tid)==play(s,tid)==A['fen']
    assert halt(s,tid)['pair']['pair']==3
