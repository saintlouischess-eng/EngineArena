import json
import chess
import pytest
from arena.store import Store
from arena import opening_history as h


def pos(seq):
    b=chess.Board()
    for move in seq.split():
        b.push_uci(move)
    return dict(fen=b.fen(),moves=seq.split(),name=seq,start_fen=chess.STARTING_FEN)


a,b,c=[dict(name=n,sha256=n*64,threads=1,hash=1) for n in 'abc']
one=pos('g1f3 g8f6 g2g3 g7g6')
trans=pos('g2g3 g7g6 g1f3 g8f6')
two=pos('e2e4 c7c5')
three=pos('c2c4 e7e5')
bullet=dict(kind='fischer',seconds=45,increment=.5)


@pytest.fixture
def store(tmp_path):
    s=Store(tmp_path,strict_openings=True)
    try:yield s
    finally:s.close()


def make(s,players=(a,b),pool=(one,two),**settings):
    t=s.create_tournament('Opening guard',list(players),dict({'cycles':1,'opening_policy':'pair'},**settings),list(pool),backup=False)
    tid=t['id'];s.set_state(tid,'running');s.fill_queue(tid,16)
    return tid


def test_opponent_specific_and_time_aware(store):
    s=store
    first=make(s)
    assert s.claim(first)['opening']['fen']==one['fen']
    other=make(s,(a,c))
    assert s.claim(other)['opening']['fen']==one['fen']
    changed=make(s,time_control=bullet)
    assert s.claim(changed)['opening']['fen']==one['fen']
    assert s.claim(make(s,(dict(a,sha256='d'*64),b)))['opening']['fen']==one['fen']
    new=make(s,(b,dict(a,name='renamed',threads=8,hash=512)),(trans,two))
    second=s.claim(new)
    assert second['opening']['fen']==two['fen']
    assert second['opening']['history_skipped']==1
    assert s.claim(first)['opening']['fen']==one['fen']
    assert s.claim(new)['opening']==second['opening']
    assert s.opening_history_status()['substitutions']==1


def test_exact_handicap_staged_nodes_and_variant():
    swap=dict(kind='fischer',increment=0,seconds=45)
    assert h.clock(swap)==h.clock(dict(kind='sudden_death',seconds=45.0))
    assert h.scope(['a','b'],[swap,bullet],False)==h.scope(['b','a'],[bullet,swap],False)
    assert h.scope(['a','b'],[swap,bullet],False)!=h.scope(['a','b'],[bullet,swap],False)
    assert h.scope(['a','b'],[swap,bullet],False)!=h.scope(['a','b'],[swap,bullet],True)
    assert h.clock(dict(kind='nodes',nodes=60))!=h.clock(dict(kind='depth',depth=60))
    x=dict(kind='staged',stages=[dict(moves=40,seconds=491)],repeat=True)
    assert h.clock(x)!=h.clock(dict(x,repeat=False))
    assert h.clock(x)==h.clock(dict(x,stages=[dict(moves=40,seconds=491.0,increment=0)]))


def test_build_identity():
    assert h.build(a)==h.build(dict(a,name='A2',path='new.exe',hash=4,options={'Hash':4,'Threads':2}))
    assert h.build(dict(a,args=['-jar','A.jar']))!=h.build(dict(a,args=['-jar','B.jar']))
    assert h.build(a)!=h.build(dict(a,options={'Use MCTS':True}))
    assert h.build(a)!=h.build(dict(a,options={'Personality':'rebel6'}))
    assert h.build(a)!=h.build(dict(a,fingerprints={'networks':[dict(sha256='1'*64)]}))


def test_position_identity():
    assert h.position(one['fen'],False)==h.position(trans['fen'],False)
    assert h.position(one['fen'],False)==h.position(one['fen'].rsplit(' ',2)[0]+' 1 44',False)
    assert h.position(one['fen'],False)!=h.position(one['fen'].replace(' KQkq ',' KQ '),False)
    assert h.position(one['fen'],False)!=h.position(one['fen'].replace(' w ',' b '),False)
    f=pos('e2e4 a7a6 e4e5 d7d5')['fen']
    assert h.position(f,False)!=h.position(f.replace(' d6 ',' - '),False)
    f=pos('e2e4')['fen']
    assert h.position(f,False)==h.position(f.replace(' - ',' e3 '),False)


def test_match_batch_atomic_substitution_and_exhaustion(store):
    s=store
    s.claim(make(s))
    tid=make(s,cycles=3)
    limits=dict(threads=0,memory_mb=0,gpu={})
    choices,_=s.dispatch_match(tid,limits,dict(cpu_budget=24,memory_budget_mb=4096,gpu_limits={}),6)
    games=[g for g,_,_ in choices]
    assert len(games)==2 and games[0]['opening']==games[1]['opening']
    assert games[0]['opening']['fen']==two['fen']
    with pytest.raises(h.Blocked,match='used every'):
        s.claim(tid)
    assert s.one("SELECT count(*) n FROM games WHERE tid=? and state='pending'",(tid,))['n']==4


def test_reservation_rollback_and_fixed(store):
    s=store
    tid=make(s)
    with pytest.raises(RuntimeError,match='rollback'):
        with s.tx():
            g=s.one('SELECT * FROM games WHERE tid=? LIMIT 1',(tid,))
            s._claim_row(g,json.loads(g['opening']))
            raise RuntimeError('rollback')
    assert not s.opening_history_status()['reserved']
    assert s.claim(tid)
    with pytest.raises(h.Blocked,match='already used'):
        s.claim(make(s,opening_policy='fixed'))


def test_single_game_cannot_reuse_first_position(store):
    s=store
    s.claim(make(s,paired=False))
    assert s.claim(make(s,(b,a),paired=False))['opening']['fen']==two['fen']
    assert s.claim(make(s,(a,b),[dict(fen=chess.STARTING_FEN)]))
    with pytest.raises(h.Blocked):
        s.claim(make(s,(a,b),[dict(fen=chess.STARTING_FEN)]))


def test_migration_recovery_and_persistence(tmp_path):
    s=Store(tmp_path,strict_openings=True)
    tid=make(s)
    g=s.claim(tid);s.finish(g['aid'],'1-0','fixture')
    s.db.executescript('DROP TABLE opening_history_state;DROP TABLE opening_gaps;DROP TABLE opening_history;')
    s.close()
    s=Store(tmp_path,strict_openings=True)
    try:
        assert s.opening_history_status()['scanned']==1
        assert s.opening_history_status()['reserved']==1
        s.set_state(tid,'running')
        assert s.claim(tid)['opening']['fen']==one['fen']
        assert s.claim(make(s))['opening']['fen']==two['fen']
    finally:s.close()


def test_incomplete_evidence_blocks_only_match_and_restores(store):
    s=store
    tid=make(s)
    g=s.claim(tid);s.finish(g['aid'],'1-0','fixture')
    match=h.scope([h.build(a),h.build(b)],[dict(kind='fischer',seconds=180,increment=2)]*2,False)
    s.db.execute('DELETE FROM opening_history')
    s.db.execute('INSERT INTO opening_gaps VALUES (?,?,?,?)',(g['id'],match,b'prior',0))
    new=make(s)
    with pytest.raises(h.Blocked,match='older results'):s.claim(new)
    assert s.claim(make(s,time_control=bullet))
    assert s.claim(make(s,(a,c)))
    evidence={g['id']:dict(tid=tid,aid=g['aid'],pair=0,result='1-0',moves=one['moves'],fen=two['fen'])}
    with pytest.raises(ValueError):h.restore(s,evidence)
    assert h.summary(s)['unresolved']==1
    evidence[g['id']]['fen']=one['fen']
    assert h.restore(s,evidence)['imported']==1
    assert h.restore(s,evidence)['imported']==0
    assert s.claim(new)['opening']['fen']==two['fen']
