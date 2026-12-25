"""Failure attribution is evidence only. It must never change adjudication."""
import asyncio
import contextlib
import json
import time

from arena import delay_watch as dw, replay
from arena.tournament_diagnostics import diagnose
from arena.store import Store
from test_game_archive import create

def test_post_deadline_move_preserves_original_verdict():
    from types import SimpleNamespace as Obj
    from arena.clock_audit import shutdown_evidence,timing
    engine=Obj(search_started=20.,process=Obj(stdin=Obj(quit_started=22.5)),
               search=Obj(receipt=Obj(snapshot=lambda:('e2e4',22.75,None))))
    d=timing('deadline',2.01,2.)
    shutdown_evidence(d,engine)
    assert d['after_quit'] and d['pipe_at']==2.75 and d['quit_at']==2.5
    assert d['elapsed']==2.01 and d['kind']=='deadline' and d['late_by'] is None

def samples(worker=(),external=(),loop=()):
    return {k:(0,gaps) for k,gaps in zip(('worker','external','loop'),(worker,external,loop))}

search=[(1.,2.,8,'black',True)]

def test_only_time_on_clock_counts():
    # Gaps after the deadline and an earlier pause between moves are unrelated.
    gaps=[(.2,.9),(2.,3.)]
    assert dw.classify(search,samples(gaps,gaps,gaps),0,True)['kind']=='clear'
    assert dw.classify(search,samples(gaps,gaps,gaps),0) is None
    assert dw.classify([],samples(gaps,gaps,gaps),0,True) is None
    # Two independent stalls on the same move need actual overlap.
    a=dw.classify(search,samples([(1.,1.4)],[(1.45,1.95)]),0,True)
    assert a['kind']=='worker' and not any(e['kind']=='shared' for e in a['events'])
    a=dw.classify(search,samples([(1.,1.4)],[(1.3,1.95)]),0,True)
    assert a['kind']=='worker'

def test_shared_and_partial_coverage():
    both=samples([(1.,2.8)],[(1.2,2.3)])
    r=dw.classify(search,both,0,True)
    assert r['kind']=='shared' and r['complete']
    assert r['events'][0]['shared_ms']==750
    assert r['events'][0]['side']=='black' and r['events'][0]['terminal']
    both['external']=(None,[])
    r=dw.classify(search,both,0,True)
    assert r['kind']=='worker' and not r['complete']
    both['worker']=(0,[])
    assert dw.classify(search,both,0,True)['kind']=='unknown'

def test_local_only_and_earlier_moves():
    gap=[(1.1,1.55)]
    assert dw.classify(search,samples(loop=gap),0,True)['kind']=='loop'
    assert dw.classify(search,samples(external=gap),0,True)['kind']=='external'
    before=[(1.,2.,7,'white',False),(4.,5.,8,'black',True)]
    r=dw.classify(before,samples(gap,gap),0,True)
    assert all(not e['terminal'] and e['ply']==7 for e in r['events'])
    assert dw.classify(before[:1],samples(loop=gap),0) is None

def test_ring_coverage_and_live_gap():
    buf=[0]*dw.SIZE
    for i in range(1,dw.CAP+10):
        dw.beat(buf,i*10**9)
    first,gaps=dw.snapshot(buf,dw.CAP+9.5)
    assert first==9 and len(gaps)==dw.CAP+1 and gaps[-1]==(dw.CAP+9,dw.CAP+9.5)
    assert dw.snapshot(buf,9999,False)==(None,[])
    buf[0]+=1
    assert dw.snapshot(buf,9999)==(None,[])

def test_official_attempt_only_persistence(tmp_path):
    with contextlib.closing(Store(tmp_path)) as s:
        tid=create(s)
        g=s.claim(tid)
        review=dw.classify(search,samples([(1.,2.)],[(1.,2.)]),0,True)
        clocks={'black':{'search_failure':dict(kind='deadline',elapsed=1.02,allowance=1.)}}
        s.finish_batch([(g['aid'],'1-0','timeout','',{},clocks,[],review)])
        s.finish_batch([(g['aid'],'0-1','crash','',{},clocks,[],None)])
        a=s.game_detail(g['id'])['attempts'][0]
        assert a['reason']=='timeout' and a['result']=='1-0' and a['delay_review']==review
        assert a['clock_audit']['elapsed']==1.02
    with contextlib.closing(Store(tmp_path)) as s:
        assert replay.read(s.path,g['id'])['attempts'][0]['delay_review']==review
        info=diagnose(s.path,tid,dict(reserve=0))
        assert info['delay_reviews'][0]['aid']==g['aid']
        assert not diagnose(s.path,tid,dict(reserve=0,review_offset=100))['delay_reviews']
        assert g['aid'] not in json.dumps(info['support'])
        s.db.execute('UPDATE games SET invalid=1 WHERE id=?',(g['id'],))
        assert not diagnose(s.path,tid,dict(reserve=0))['delay_reviews']
        s.db.execute('DELETE FROM attempts WHERE id=?',(g['aid'],))
        assert not s.one('SELECT 1 FROM delay_reviews')

def test_witness_runs_independently_and_closes():
    async def run():
        probe=dw.DelayWatch()
        probe.start()
        try:
            for _ in range(200):
                await asyncio.sleep(.04)
                if probe.state()=='active':break
            assert probe.state()=='active'
            before=probe.external[1]
            start=time.perf_counter()
            time.sleep(.4)  # Only the test event loop is blocked.
            end=time.perf_counter()
            assert probe.external[1]>before
            r=probe.review([(start,end,1,'white',True)],True)
            assert any(e['kind']=='loop' for e in r['events'])
            assert r['kind']!='shared'
        finally:
            probe.close()
        assert probe.process is None and not probe.thread.is_alive()
    asyncio.run(run())
