"""Checks for the tournament desk, actual result colour and saved settings."""
import asyncio
from contextlib import closing
from types import SimpleNamespace

from aiohttp.test_utils import TestClient,TestServer
import pytest

from arena.hardware import Sampler
from arena.server import create_app
from arena.store import Store
from arena import rr_roster
from arena.standings import read_snapshot


def fixture(s,form,n):
    t=s.create_tournament('Desk test',[{'name':str(i)} for i in range(n)],
        {'format':form,'cycles':7,'recording_mode':'archive'},backup=False)
    tid=t['id']
    s.set_state(tid,'running')
    s.fill_queue(tid,12)
    return tid


def compare(s,tid):
    summary=read_snapshot(s.path,tid,compact=True)
    rows=s.rows('''SELECT g.id,g.number,g.white,g.black,g.official,a.result
                  FROM games g JOIN attempts a ON g.official=a.id WHERE g.tid=? AND g.invalid=0
                  ORDER BY g.number''',(tid,))
    assert summary['official_games']==len(rows)
    assert summary['outcomes']=={k:sum(r['result']==v for r in rows)
        for k,v in [('white','1-0'),('draws','1/2-1/2'),('black','0-1')]}
    if summary['state']=='paused' and rows:
        last=summary['featured_game']
        assert last['id']==rows[-1]['id'] and last['result']==rows[-1]['result']
        assert last['white']==str(rows[-1]['white']) and last['black']==str(rows[-1]['black'])
    else:
        assert summary['featured_game'] is None


@pytest.mark.parametrize('form,n',[('self_play',1),('match',2),('round_robin',5),('gauntlet',4)])
def test_outcomes_are_official_and_count_each_game_once(tmp_path,form,n):
    with closing(Store(tmp_path)) as s:
        tid=fixture(s,form,n)
        s.set_state(tid,'paused')
        assert s.snapshot(tid,compact=True)['initial_fen'].startswith('rnbqkbnr/')
        s.set_state(tid,'running')
        compare(s,tid)
        for i in range(12):
            g=s.claim(tid)
            s.finish(g['aid'],('0-1','0-1','1-0','1/2-1/2')[i%4],'fixture')
            compare(s,tid)
        s.set_state(tid,'paused')
        compare(s,tid)
        for mode in ['diagnostic','replacement']:
            s.requeue(tid,[g['id']],mode=mode)
            s.set_state(tid,'running')
            next_game=s.claim(tid,g['id'])
            s.finish(next_game['aid'],'1-0','fixture')
            s.set_state(tid,'paused')
            compare(s,tid)
        if form=='round_robin':
            changes=rr_roster.preview(s,tid,[1],result_policy='ratings_only')
            rr_roster.change(s,tid,[1],[],changes['expected'],result_policy='ratings_only')
            compare(s,tid)


def test_missing_swap_counter_does_not_discard_memory_and_cpu(tmp_path,monkeypatch):
    def unsupported():
        raise RuntimeError('PdhAddEnglishCounterW failed')
    monkeypatch.setattr('arena.hardware.psutil.swap_memory',unsupported)
    sampler=Sampler(tmp_path)
    monkeypatch.setattr(sampler.cpu_usage,'sample',lambda:[10,40])
    sampler.collect()
    value=sampler.collect()
    assert value['metrics']['cpu_percent']==25
    assert value['metrics']['ram_used']>0
    assert value['metrics']['swap_used'] is None and 'swap_used' in value['notes']


def test_compact_status_hides_large_profiles_but_compatibility_api_still_works(tmp_path):
    async def run():
        app=await create_app(tmp_path,'test')
        runner=app['runner']
        async with TestClient(TestServer(app),headers={'X-Arena-Token':'test'}) as client:
            runner.scheduler.cancel()
            await asyncio.gather(runner.scheduler,return_exceptions=True)
            profile={'id':'sample','name':'One','path':'local-private-path',
                     'threads':1,'hash':32,'advertised':{'some option':'x'*20000}}
            runner.live['1']=dict(tid='t',game='g',white=profile,black=profile)
            normal=await (await client.get('/api/status')).json()
            small=await (await client.get('/api/status?compact=1')).json()
            assert 'path' in normal['live'][0]['white']
            assert small['live'][0]['white']=={'id':'sample','name':'One','threads':1,'hash':32}
            assert 'durability' in small and small['worker_rss_bytes']>0
            runner.live.clear()
    asyncio.run(run())
