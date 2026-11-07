"""Rating display/export regressions using isolated, attributed game evidence."""
import csv
import io
from contextlib import closing

from arena.rating_center_report import history
from arena.store import Store
from test_rating_center import profile, tournament, finish, read
from test_rating_families import seed


def test_entry_history_is_independent_of_best_version_display(tmp_path):
    with closing(Store(tmp_path)) as s:
        seed(s)
        all_rows = read(s)['items']
        best_ids = {r['id'] for r in read(s, versions='best')['items']}
        entry = next(r for r in all_rows if r['id'] not in best_ids)
        query = {'category': 'blitz', 'entry': entry['id']}
        baseline = history(s.path, query)
        assert baseline['items'] and all(x['rating'] for x in baseline['items'])
        selected = history(s.path, {**query, 'versions': 'best'})
        assert [x['rating'] for x in selected['items']] == [x['rating'] for x in baseline['items']]
        # Evidence filters still apply, even though the presentation filter does not.
        assert history(s.path, {**query, 'versions': 'best', 'tid': 'not-this-stage'})['items'] == []


def test_all_category_csv_preserves_each_category_game_counts(tmp_path):
    with closing(Store(tmp_path)) as s:
        for tc, results in [({'kind': 'fischer', 'seconds': 180, 'increment': 2}, ['1-0', '1/2-1/2']),
                            ({'kind': 'fischer', 'seconds': 30, 'increment': .5}, ['0-1', '1/2-1/2'])]:
            tid = tournament(s, tc=tc)
            finish(s, tid, results)
            s.set_state(tid, 'paused')
        combined = list(csv.DictReader(io.StringIO(read(s, category='all', export='csv'))))
        for category in ('blitz', 'bullet'):
            separate = {r['Configuration ID']: r for r in csv.DictReader(io.StringIO(read(s, category=category, export='csv')))}
            for r in (r for r in combined if r['Category'] == category):
                for field in ('Games', 'Wins', 'Draws', 'Losses', 'Rating', 'CI lower', 'CI upper', 'Samples'):
                    assert r[field] == separate[r['Configuration ID']][field], (category, field)
        for r in (r for r in combined if r['Category'] == 'classical'):
            assert [r[k] for k in ('Games', 'Wins', 'Draws', 'Losses')] == ['0'] * 4
            assert r['Rating'] == ''
        assert all(r['games'] == 4 for r in read(s, category='all')['items'])


def test_out_of_range_rating_page_recovers_after_evidence_changes(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid = tournament(s)
        finish(s, tid, ['1-0', '1/2-1/2'])
        baseline = read(s)
        recovered = read(s, offset=50)
        assert recovered['offset'] == 0
        assert recovered['items'] == baseline['items']
        assert read(s, offset=1)['items'] == baseline['items'][1:]
        empty = read(s, offset=50, q='absent-engine')
        assert empty['offset'] == 0 and empty['items'] == []


def test_out_of_range_rating_page_selects_last_surviving_page(tmp_path):
    with closing(Store(tmp_path)) as s:
        # Single games suffice for paging; disconnected estimates must still appear.
        tid = s.create_tournament('Paging', [profile(f'Engine {i}') for i in range(60)],
                                  {'format': 'round_robin', 'paired': False, 'cycles': 1})['id']
        s.set_state(tid, 'running')
        s.fill_queue(tid, 100)
        finish(s, tid, ['1/2-1/2'] * 60)
        all_rows = read(s, export='json')['items']
        assert len(all_rows) > 50
        recovered = read(s, offset=100)
        assert recovered['offset'] == 50
        assert recovered['items'] == all_rows[50:]
