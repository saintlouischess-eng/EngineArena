"""Round-robin admission must make the same choices before and after batching."""
import json
import sqlite3
from contextlib import closing
from copy import deepcopy

import pytest

from arena.openings import tournament_clocks
from arena.resources import usage, game_cost
from arena.store import Store, SavingError
from arena.tournament_extend import extend, preview
from test_core import profile

LIMITS = dict(cpu_budget=28, memory_budget_mb=8192, gpu_limits={'gpu': 2})


def tournament(store, n=12, **overrides):
    profiles = [profile(f'original-{i}') | dict(extra_memory_mb=2) for i in range(n)]
    profiles[1].update(time_control={'kind': 'fischer', 'seconds': 2.5, 'increment': .1})
    if overrides.pop('mixed', False):
        for i in (0, 4):
            profiles[i].update(gpu_group='gpu', threads=2)
    settings = dict(format='round_robin', paired=True, cycles=2, concurrency=28, **LIMITS)
    settings.update(overrides)
    tid = store.create_tournament('Reservation check', profiles, settings, backup=False)['id']
    store.set_state(tid, 'running')
    store.fill_queue(tid, 56)
    return tid


def add(s, tid, mode):
    s.set_state(tid, 'paused')
    new = [profile('new-a') | dict(extra_memory_mb=1), profile('new-b') | dict(extra_memory_mb=1)]
    expected = preview(s, tid, new, mode)['expected']
    extend(s, tid, new, expected, mode)
    s.set_state(tid, 'running')


def batch(s, tid, available=28, *, limits=LIMITS, occupied=None, scan=None):
    used = occupied or usage([])
    before = deepcopy(used)
    selected = s.dispatch(tid, used, limits, scan, reservations=available)
    assert used == before
    if not selected['game']:
        return [], selected
    entries = [(selected['game'], selected['white'], selected['black'])] + selected['additional']
    assert 1 <= len(entries) <= min(available, 32)
    assert len({g['id'] for g, _, _ in entries}) == len(entries)
    settings = s.runtime_tournament(tid)['settings']
    for g, wp, bp in entries:
        assert g['starting_clocks_saved']
        assert wp['id'] == s.participant(tid, g['white'])['id']
        assert bp['id'] == s.participant(tid, g['black'])['id']
        row = s.one('SELECT mode,clocks FROM attempts WHERE id=?', (g['aid'],))
        assert row['mode'] == g['mode']
        banks = tournament_clocks(settings, g['opening'], wp, bp)
        assert json.loads(row['clocks']) == {side: banks[color].snapshot() | {'elapsed': 0}
                                              for side, color in [('white', True), ('black', False)]}
    return entries, selected


def play(s, tid, grouped, count=2, limit=28):
    schedule = []
    cursor = None
    for wave in range(count):
        s.fill_queue(tid, limit * 2)
        active = []
        while len(active) < limit:
            used = usage([{'resource_cost': game_cost(w, b)} for _, w, b in active])
            if grouped:
                items, selected = batch(s, tid, limit-len(active), occupied=used, scan=cursor)
            else:
                selected = s.dispatch(tid, used, LIMITS, cursor)
                items = [(selected['game'], selected['white'], selected['black'])] if selected['game'] else []
            cursor = selected['scan']
            if not items:
                break
            active += items
        seen = usage([{'resource_cost': game_cost(w, b)} for _, w, b in active])
        assert seen['threads'] <= 28 and seen['gpu'].get('gpu', 0) <= 2
        for g, _, _ in active:
            schedule.append((wave, g['number'], g['leg'], g['white'], g['black'], g['opening']))
            s.finish(g['aid'], '1/2-1/2', 'fixture')
    return schedule


@pytest.mark.parametrize('mode', ['catch_up','balanced','after_existing'])
@pytest.mark.parametrize('order', ['legacy','shuffle','balanced','matchup'])
def test_same_games_catchup_and_resource_decisions(tmp_path, mode, order):
    outputs=[]
    for grouped in (False, True):
        with closing(Store(tmp_path/str(grouped))) as s:
            tid = tournament(s, mixed=True, schedule_order=order, schedule_seed=313, opening_policy='round')
            initial = play(s, tid, grouped)
            add(s, tid, mode)
            tail = play(s, tid, grouped, count=3)
            assert initial and tail
            outputs.append((initial, tail))
    assert outputs[0] == outputs[1]


def test_rollback_restores_priority_and_all_new_pairs(tmp_path, monkeypatch):
    with closing(Store(tmp_path)) as store:
        tid = tournament(store)
        play(store, tid, False)
        add(store, tid, 'catch_up')
        before = store.rows('SELECT id,state FROM games ORDER BY id')
        original = store._claim_row
        calls = []
        def fail(g, *args):
            record = original(g, *args)
            calls.append(record['number'])
            if len(calls) == 2:
                raise sqlite3.OperationalError('injected write error')
            return record
        # Tests exercise both actions even on a slow host.
        from arena import scheduling
        from types import SimpleNamespace
        monkeypatch.setattr(scheduling, 'time', SimpleNamespace(monotonic=lambda: 0))
        monkeypatch.setattr(store, '_claim_row', fail)
        with pytest.raises(SavingError, match='injected'):
            batch(store, tid, 5)
        assert store.rows('SELECT id,state FROM games ORDER BY id') == before
        assert not store.one('SELECT id FROM attempts WHERE ended IS NULL')
        assert not store.db.in_transaction
        assert store.failure
        monkeypatch.setattr(store, '_claim_row', original)
        store.retry_saving()
        assert store.runtime_tournament(tid)['state'] == 'paused'
        store.set_state(tid, 'running')
        entries, _ = batch(store, tid, 5)
        assert [g['number'] for g, _, _ in entries[:2]] == calls


def test_wave_is_bounded_and_recoverable(tmp_path, monkeypatch):
    from arena import scheduling
    from types import SimpleNamespace
    monkeypatch.setattr(scheduling, 'time', SimpleNamespace(monotonic=lambda: 0))
    with closing(Store(tmp_path)) as store:
        tid = tournament(store, n=32)
        revision = store.revision
        items, _ = batch(store, tid, 75, limits=LIMITS | {'cpu_budget': 128})
        assert len(items) == 32
        assert store.revision == revision + 1
        assert store.one("SELECT count(*) n FROM games WHERE state='running'")['n'] == 32
        assert store.one('SELECT count(*) n FROM attempts WHERE clocks IS NOT NULL')['n'] == 32
        ids = {g['id'] for g, _, _ in items}
    with closing(Store(tmp_path)) as store:
        assert store.runtime_tournament(tid)['state'] == 'paused'
        assert store.one("SELECT count(*) n FROM attempts WHERE reason='interrupted'")['n'] == 32
        assert not store.one('SELECT 1 FROM rc_games')
        store.set_state(tid,'running')
        resumed, _ = batch(store, tid, 32, limits=LIMITS | {'cpu_budget': 128})
        assert {g['id'] for g, _, _ in resumed} == ids
        assert all(g['seq']==2 for g, _, _ in resumed)


def test_pause_and_current_budget_are_respected(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = tournament(store)
        held, selected = batch(store, tid, 28, occupied={'threads':28, 'memory_mb':500, 'gpu':{}})
        assert not held and 'CPU' in selected['reason']
        few, _ = batch(store, tid, 28, limits=LIMITS | {'memory_budget_mb':13})
        assert 1 <= len(few) <= 2
        store.set_state(tid,'draining')
        assert not batch(store,tid)[0]
        with pytest.raises(ValueError, match='dry run'):
            store.dispatch(tid, usage([]), LIMITS, dry_run=True, reservations=5)
        store.set_state(tid,'running')
        with pytest.raises(ValueError, match='standalone'):
            store.dispatch(tid, usage([]), LIMITS | {'_local_used': usage([])}, reservations=2)


@pytest.mark.parametrize('kind', ['round_robin', 'gauntlet'])
def test_fast_completions_cannot_starve_pause(tmp_path, kind):
    """Model a game that has already completed when another board is checked."""
    import asyncio
    from arena.runner import Database, Runner

    async def run():
        db = await Database().open(tmp_path)
        runner = Runner(db)
        tid = await asyncio.get_running_loop().run_in_executor(
            db.executor, lambda: tournament(db.store, n=8, format=kind, cycles=100, concurrency=8))
        offered = asyncio.Event()
        launches = []
        normal_call = db.call
        async def call(method, *args, **kwargs):
            if method == 'dispatch':
                # There is always more work than one turn can dispatch.
                await asyncio.sleep(0)
                if len(launches) >= 200:
                    raise AssertionError('control request was starved by new launches')
                return dict(game={'id':'instant'}, white={}, black={}, scan=None)
            return await normal_call(method, *args, **kwargs)
        db.call = call
        def instant(*_):
            launches.append(1)
            offered.set()
        runner._launch = instant
        try:
            await runner.start()
            await asyncio.wait_for(offered.wait(), timeout=12)
            async with asyncio.timeout(12):
                async with runner.lifecycle_lock:
                    assert not runner.error and 0 < len(launches) <= 32
                    await runner.pause(tid)
        finally:
            await runner.close()
    asyncio.run(run())
