"""Replacement fairness regressions use disposable stores; no engine processes run."""
from collections import Counter
from contextlib import closing
from copy import deepcopy
import json

import pytest

from arena import rr_roster
from arena.store import Store
from arena.tournament_extend import extend, preview
from test_core import profile


EMPTY = {'threads': 0, 'memory_mb': 0, 'gpu': {}}
LIMITS = {'cpu_budget': 4, 'memory_budget_mb': 8192, 'gpu_limits': {}}


def _count(store, tid, slot):
    row = store.one('SELECT w+d+l n FROM aggregates WHERE tid=? AND a=? AND b=-1', (tid, slot))
    return row['n'] if row else 0


def _original_field(store, order='balanced'):
    tournament = store.create_tournament(
        'Repeated replacement fairness', [profile('original-' + str(i)) for i in range(8)],
        {'format': 'round_robin', 'cycles': 1, 'paired': True,
         'opening_policy': 'round', 'schedule_order': order}, backup=False,
    )
    tid = tournament['id']
    store.set_state(tid, 'running')
    store.fill_queue(tid, 16)
    for _ in range(16):
        game = store.claim(tid)
        assert game
        store.finish(game['aid'], '1/2-1/2', 'fixture')
    store.set_state(tid, 'paused')
    return tid


def _add(store, tid, name, mode='catch_up', **overrides):
    store.set_state(tid, 'paused')
    entrants = [profile(name) | overrides]
    proposal = preview(store, tid, entrants, mode)
    return extend(store, tid, entrants, proposal['expected'], mode)


def _play(store, tid, count, forbidden=()):
    store.set_state(tid, 'running')
    played = []
    scan = None
    for _ in range(count * 20 + 20):
        store.fill_queue(tid, 2)
        selected = store.dispatch(tid, EMPTY, LIMITS, scan, limit=16)
        scan = selected['scan']
        if not (game := selected['game']):
            continue
        assert not set(forbidden).intersection((game['white'], game['black']))
        played.append(game)
        store.finish(game['aid'], '1/2-1/2', 'fixture')
        if len(played) == count:
            return played
    raise AssertionError(f'Only {len(played)} of {count} fixture games were dispatched')


def _two_catchup_cohorts(store, order='balanced'):
    tid = _original_field(store, order)
    _add(store, tid, 'earlier-replacement')
    _play(store, tid, 4)
    before = _count(store, tid, 8)
    assert before == 4
    _add(store, tid, 'later-replacement')
    return tid, before


@pytest.mark.parametrize('order', ['balanced', 'shuffle', 'matchup'])
def test_earlier_replacement_keeps_receiving_games_after_later_addition(tmp_path, order):
    with closing(Store(tmp_path)) as store:
        tid, before = _two_catchup_cohorts(store, order)
        old_results = store.rows('SELECT * FROM attempts ORDER BY id')
        _play(store, tid, 24)
        assert _count(store, tid, 8) > before, 'Earlier cohort lost its catch-up priority'
        assert _count(store, tid, 9) > 0
        assert store.rows('SELECT * FROM attempts WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id',
                          (json.dumps([row['id'] for row in old_results]),)) == old_results


def test_legacy_repeated_additions_recover_fairness_from_archives_after_restart(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid, before = _two_catchup_cohorts(store)
        settings = store.tournament(tid)['settings']
        # Existing installed tournaments predate per-extension admission modes.
        for segment in settings['rr_extensions']:
            segment.pop('admission_mode', None)
        store.execute('UPDATE tournaments SET settings=? WHERE id=?', (json.dumps(settings), tid))
        games = store.rows('SELECT id,number,opening,official FROM games ORDER BY id')
        ledger = store.rows('SELECT * FROM rc_games ORDER BY gid')
    with closing(Store(tmp_path)) as store:
        assert store.rows('SELECT id,number,opening,official FROM games ORDER BY id') == games
        assert store.rows('SELECT * FROM rc_games ORDER BY gid') == ledger
        _play(store, tid, 24)
        assert _count(store, tid, 8) > before
        assert _count(store, tid, 9) > 0


def test_latest_after_existing_does_not_disable_earlier_catchup(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        _add(store, tid, 'earlier-catchup', 'catch_up')
        _add(store, tid, 'later-after-existing', 'after_existing')
        first = _play(store, tid, 1)[0]
        assert 8 in (first['white'], first['black'])
        assert 9 not in (first['white'], first['black'])


def test_earlier_after_existing_mode_is_not_silently_changed_to_catchup(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        _add(store, tid, 'earlier-after-existing', 'after_existing')
        _add(store, tid, 'later-catchup', 'catch_up')
        _play(store, tid, 10)
        assert _count(store, tid, 8) == 0
        assert _count(store, tid, 9) > 0


def test_earlier_balanced_mode_survives_a_later_addition(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        _add(store, tid, 'earlier-balanced', 'balanced')
        _add(store, tid, 'later-after-existing', 'after_existing')
        first, second = _play(store, tid, 2)
        assert 8 in (first['white'], first['black'])
        assert 8 not in (second['white'], second['black'])
        assert 9 not in (second['white'], second['black'])


def test_successive_balanced_cohorts_share_priority_turns(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        _add(store, tid, 'earlier-balanced', 'balanced')
        _add(store, tid, 'later-balanced', 'balanced')
        played = _play(store, tid, 6)
        assert 8 in (played[0]['white'], played[0]['black'])
        assert 9 in (played[2]['white'], played[2]['black'])
        assert all(not {8, 9}.intersection((game['white'], game['black'])) for game in (played[1], played[3], played[5]))
        assert 0 < _count(store, tid, 8) < 16
        assert 0 < _count(store, tid, 9) < 18


def test_resource_blocked_earlier_cohort_does_not_block_eligible_cohort(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        _add(store, tid, 'too-many-threads', threads=128)
        _add(store, tid, 'fits-one-thread')
        played = _play(store, tid, 6, forbidden={8})
        assert any(9 in (game['white'], game['black']) for game in played)
        assert _count(store, tid, 8) == 0


def test_blocked_pending_window_does_not_hide_later_eligible_recorded_pair(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        blocked = store.participant(tid, 0) | {'threads': 128}
        store.execute('UPDATE participants SET profile=? WHERE tid=? AND slot=0', (json.dumps(blocked), tid))
        _add(store, tid, 'catchup')
        store.set_state(tid, 'running')
        store.fill_queue(tid, 200)
        assert store.one('SELECT count(*) n FROM games WHERE tid=?', (tid,))['n'] == store.tournament(tid)['total']
        first_pending = store.rows('''SELECT white,black FROM games WHERE tid=? AND state='pending'
            AND (white=8 OR black=8) ORDER BY number LIMIT 2''', (tid,))
        assert all(0 in (game['white'], game['black']) for game in first_pending)
        scan = None
        seen = []
        for _ in range(8):
            selected = store.dispatch(tid, EMPTY, LIMITS, scan, limit=2)
            scan = selected['scan']
            if game := selected['game']:
                assert 0 not in (game['white'], game['black'])
                seen.append(game)
                store.finish(game['aid'], '1/2-1/2', 'fixture')
        assert any(8 in (game['white'], game['black']) for game in seen)


def test_lagging_member_is_not_hidden_behind_caught_up_member_pending_rows(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        additions = [profile('already-ahead'), profile('still-behind')]
        proposal = preview(store, tid, additions, 'catch_up')
        extend(store, tid, additions, proposal['expected'], 'catch_up')
        store.set_state(tid, 'running')
        store.fill_queue(tid, 200)
        # Finish later matchups of the first entrant, leaving its earliest pair
        # pending ahead of the second entrant's games in the admission window.
        for row in store.rows('''SELECT id FROM games WHERE tid=? AND invalid=0
                AND (white=8 OR black=8) AND white<>9 AND black<>9
                ORDER BY number DESC LIMIT 10''', (tid,)):
            game = store.claim(tid, row['id'])
            store.finish(game['aid'], '1/2-1/2', 'fixture')
        assert _count(store, tid, 8) == 10 and _count(store, tid, 9) == 0
        scan = None
        seen = []
        for _ in range(8):
            selected = store.dispatch(tid, EMPTY, LIMITS, scan, limit=2)
            scan = selected['scan']
            if game := selected['game']:
                seen.append(game)
                store.finish(game['aid'], '1/2-1/2', 'fixture')
        assert any(9 in (game['white'], game['black']) for game in seen), 'Pending lookahead concealed the lagging entrant'
        assert _count(store, tid, 8) == 10


def test_catchup_counts_games_in_flight_before_claiming_more(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        _add(store, tid, 'catchup')
        store.set_state(tid, 'running')
        running = []
        scan = None
        for _ in range(6):
            store.fill_queue(tid, 2)
            selected = store.dispatch(tid, EMPTY, LIMITS | {'cpu_budget': 64}, scan)
            scan = selected['scan']
            assert selected['game']
            running.append(selected['game'])
        assert all(8 in (game['white'], game['black']) for game in running[:5])
        assert 8 not in (running[5]['white'], running[5]['black'])
        for game in running:
            store.finish(game['aid'], '1/2-1/2', 'fixture')


def test_dry_run_repeated_cohorts_does_not_write_games_attempts_or_settings(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid, _ = _two_catchup_cohorts(store)
        store.set_state(tid, 'running')
        tables = ['games', 'attempts', 'aggregates', 'tournaments', 'rc_games']
        before = {table: store.rows('SELECT * FROM ' + table + ' ORDER BY 1') for table in tables}
        cursor_names = ['rr_priority_last', 'rr_priority_pending', 'rr_priority_cursors', 'rr_turns',
                        'rr_priority_credit', 'rr_priority_return']
        cursors = {name: deepcopy(getattr(store, name, None)) for name in cursor_names}
        first = store.dispatch(tid, EMPTY, LIMITS, dry_run=True)
        second = store.dispatch(tid, EMPTY, LIMITS, dry_run=True)
        assert first['game'] and second['game']
        assert first['game'] == second['game']
        assert {table: store.rows('SELECT * FROM ' + table + ' ORDER BY 1') for table in tables} == before
        assert {name: getattr(store, name, None) for name in cursor_names} == cursors


@pytest.mark.parametrize('mode', ['balanced', 'after_existing'])
def test_legacy_archive_preserves_earlier_noncatchup_mode_after_restart(tmp_path, mode):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        _add(store, tid, 'earlier-mode', mode)
        _add(store, tid, 'later-after-existing', 'after_existing')
        settings = store.tournament(tid)['settings']
        for segment in settings['rr_extensions']:
            segment.pop('admission_mode', None)
        store.execute('UPDATE tournaments SET settings=? WHERE id=?', (json.dumps(settings), tid))
    with closing(Store(tmp_path)) as store:
        first = _play(store, tid, 1)[0]
        assert (8 in (first['white'], first['black'])) == (mode == 'balanced')
        assert 9 not in (first['white'], first['black'])


def test_missing_legacy_policy_keeps_conservative_original_order(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid = _original_field(store)
        _add(store, tid, 'unknown-earlier-mode', 'catch_up')
        _add(store, tid, 'known-later-mode', 'after_existing')
        settings = store.tournament(tid)['settings']
        for segment in settings['rr_extensions']:
            segment.pop('admission_mode', None)
        store.execute('UPDATE tournaments SET settings=? WHERE id=?', (json.dumps(settings), tid))
        for revision in store.rows('SELECT revision,body FROM rr_revisions WHERE tid=?', (tid,)):
            body = json.loads(revision['body'])
            body['settings'].pop('rr_admission', None)
            store.execute('UPDATE rr_revisions SET body=? WHERE tid=? AND revision=?',
                          (json.dumps(body), tid, revision['revision']))
    with closing(Store(tmp_path)) as store:
        first = _play(store, tid, 1)[0]
        assert 8 not in (first['white'], first['black'])
        assert 9 not in (first['white'], first['black'])


def test_withdrawn_cohorts_stay_excluded_and_remaining_double_rr_finishes_exactly(tmp_path):
    with closing(Store(tmp_path)) as store:
        tid, _ = _two_catchup_cohorts(store)
        _play(store, tid, 6)
        store.set_state(tid, 'paused')
        old_games = store.rows('SELECT id,number,opening,official FROM games WHERE official IS NOT NULL ORDER BY id')
        old_ledger = store.rows('SELECT * FROM rc_games ORDER BY gid')
        removed = [0, 8]
        proposal = rr_roster.preview(store, tid, removed, [], 'catch_up', 'ratings_only')
        rr_roster.change(store, tid, removed, [], proposal['expected'], 'catch_up', 'ratings_only')
        assert store.rows('SELECT * FROM rc_games ORDER BY gid') == old_ledger
        assert store.rows('SELECT id,number,opening,official FROM games WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id',
                          (json.dumps([game['id'] for game in old_games]),)) == old_games
        active = set(store.tournament(tid)['settings']['rr_active_slots'])
        remaining = proposal['total_games'] - store.one(
            'SELECT count(*) n FROM games WHERE tid=? AND invalid=0 AND official IS NOT NULL', (tid,))['n']
        _play(store, tid, remaining, forbidden=removed)
        games = store.rows('SELECT id,number,white,black,pair_no,leg,opening FROM games WHERE tid=? AND invalid=0', (tid,))
        assert len(games) == len(active) * (len(active) - 1)
        assert len({game['id'] for game in games}) == len(games)
        assert len({game['number'] for game in games}) == len(games)
        assert Counter((game['white'], game['black']) for game in games) == Counter(
            {(a, b): 1 for a in active for b in active if a != b})
        for pair_no in {game['pair_no'] for game in games}:
            pair = [game for game in games if game['pair_no'] == pair_no]
            assert len(pair) == 2
            assert pair[0]['opening'] == pair[1]['opening']
            assert (pair[0]['white'], pair[0]['black']) == (pair[1]['black'], pair[1]['white'])
        assert {_count(store, tid, slot) for slot in active} == {2 * (len(active) - 1)}
        assert store.rows('SELECT * FROM rc_games WHERE gid IN (SELECT value FROM json_each(?)) ORDER BY gid',
                          (json.dumps([row['gid'] for row in old_ledger]),)) == old_ledger
