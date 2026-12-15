"""The optional reserve drains admitted games and never auto-restarts."""
from contextlib import closing
from unittest.mock import patch
import asyncio
import pytest

from arena.store import Store
from arena.storage import settings
from arena import space_reserve
from arena.space_reserve import Reserve,GIB,STOP_NOTE
from arena.runner import Database,Runner
from test_tournament_queue import draft,command
from test_core import profile


def test_threshold_is_opt_in_and_validated(tmp_path):
    assert 'reserve_gib' not in settings()
    for value in (-1,True,1.7,'two',float('nan'),float('inf'),2**40):
        with pytest.raises(ValueError):settings({'reserve_gib':value})
    with closing(Store(tmp_path)) as s:
        assert s.save_storage_settings({'reserve_gib':14})['reserve_gib']==14
        assert s.save_storage_settings({'backup_minutes':3})['reserve_gib']==14
    with closing(Store(tmp_path)) as s:
        assert s.storage_settings['reserve_gib']==14
        assert 'reserve_gib' not in s.save_storage_settings({'reserve_gib':0})


def test_disabled_never_polls_and_failed_read_indicates_uncertainty(tmp_path):
    async def test():
        with closing(Store(tmp_path)) as s:
            r=Reserve()
            with patch.object(space_reserve,'available',side_effect=OSError('volume unavailable')) as reading:
                assert not await r.low(s) and r.reading is None
                reading.assert_not_called()
                s.save_storage_settings({'reserve_gib':5})
                assert await r.low(s) and r.reading['free'] is None
                s.save_storage_settings({'reserve_gib':0})
                assert not await r.low(s) and r.reading is None
            with patch.object(space_reserve,'available',return_value=GIB):
                s.save_storage_settings({'reserve_gib':1})
                assert not await r.low(s)
                s.save_storage_settings({'reserve_gib':2})
                assert await r.low(s) and r.reading['threshold']==2*GIB
    asyncio.run(test())


def test_queue_is_held_while_pending_games_and_results_survive(tmp_path):
    with closing(Store(tmp_path)) as s:
        a,b=draft(s,'First'),draft(s,'Second')
        s.queue_call('add',[a,b]);command(s,'run');s.queue_call('tick')
        s.fill_queue(a,4);g=s.claim(a)
        data={'threshold':GIB,'free':4,'low':True}
        s.pause_for_space({a},data)
        assert s.queue_call('summary')['mode']=='paused'
        assert s.runtime_tournament(a)['state']=='draining'
        assert s.runtime_tournament(b)['state']=='paused'
        s.finish(g['aid'],'1-0','fixture')
        s.pause_for_space(set(),data)
        assert s.runtime_tournament(a)['state']=='paused'
        rev=s.revision
        s.pause_for_space(set(),data);assert s.revision==rev
        assert s.snapshot(a)['official_games']==1
        assert s.one("select count(*) n from games where tid=? and state='pending'",(a,))['n']==3
        command(s,'run');s.queue_call('tick')
        assert s.runtime_tournament(a)['state']=='running'
        assert STOP_NOTE not in s.runtime_tournament(a)['note']


def test_live_game_finishes_on_original_clock_then_manual_resume_only(tmp_path):
    async def test():
        db=await Database().open(tmp_path)
        runner=Runner(db)
        try:
            tour=await db.call('create_tournament','Reserved',[profile('A',wait=.09),profile('B',wait=.09)],
                {'paired':True,'cycles':2,'max_plies':4,'concurrency':1,
                 'time_control':{'kind':'fischer','seconds':20,'increment':0}},backup=False)
            tid=tour['id']
            await db.call('set_state',tid,'running')
            await runner.start()
            async def wait(check):
                async def until():
                    while not await check():
                        assert not runner.error,runner.error
                        await asyncio.sleep(.03)
                await asyncio.wait_for(until(),45)
            async def active():
                return bool(runner.live)
            await wait(active)
            with patch.object(space_reserve,'available',return_value=GIB):
                await db.call('save_storage_settings',{'reserve_gib':3})
                async def drained():
                    return (await db.call('runtime_tournament',tid))['state']=='paused'
                await wait(drained)
                assert runner.status()['space_reserve']['low']
                row=await db.call('one',"select count(*) n from attempts where reason='max_plies_adjudication'")
                assert row['n']==1
                await db.call('save_storage_settings',{'reserve_gib':0})
                await asyncio.sleep(.55)
                assert await drained() and not runner.tasks
                assert not runner.status()['space_reserve']
            await db.call('set_state',tid,'running')
            async def finished():
                return (await db.call('runtime_tournament',tid))['state']=='completed'
            await wait(finished)
            final=await db.call('snapshot',tid)
            assert final['official_games']==4 and final['complete_pairs']==2
            assert not final['note'] and not runner.error
            assert (await db.call('one',"select count(*) n from attempts"))['n']==4
        finally:await runner.close()
    asyncio.run(test())
