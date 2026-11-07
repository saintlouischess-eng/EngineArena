"""Exercise the frozen worker in a disposable workspace; never opens owner data."""
from contextlib import closing
import csv
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from arena import __version__
from arena.store import Store
from arena.rating_center_report import report, history
from test_rating_families import seed
from test_rating_center import tournament, finish


def fingerprint(path):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        return {table: db.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall()
                for table in ('rc_games', 'rc_entries', 'rc_anchors', 'participants')}


def main():
    folder = ROOT / 'test-output' / ('rating-audit-package-' + time.strftime('%Y%m%d-%H%M%S'))
    folder.mkdir()
    ready = folder / 'worker-ready.json'
    with closing(Store(folder)) as store:
        seed(store)
        tid = tournament(store, tc={'kind': 'fischer', 'seconds': 30, 'increment': .5})
        finish(store, tid, ['1-0', '1/2-1/2'])
        store.set_state(tid, 'paused')
        path = store.path
    before = fingerprint(path)
    expected = report(path, {'category': 'blitz'})
    best = report(path, {'category': 'blitz', 'versions': 'best'})
    entry = next(r['id'] for r in expected['items'] if r['id'] not in {x['id'] for x in best['items']})
    expected_history = history(path, {'category': 'blitz', 'entry': entry})
    proof = {'version': __version__, 'folder': str(folder), 'passed': False, 'checks': []}
    with (folder / 'worker.log').open('w', encoding='utf-8') as log:
        process = subprocess.Popen([str(ROOT / 'release/EngineArena/worker/ArenaWorker.exe'),
                                    '--data', str(folder), '--port', '0', '--ready', str(ready)],
                                   stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
        info = None

        def api(query, body=None, raw=False):
            request = urllib.request.Request(f'http://127.0.0.1:{info["port"]}/api/{query}',
                headers={'X-Arena-Token': info['token'], 'Content-Type': 'application/json'},
                data=json.dumps(body).encode() if body is not None else None)
            with urllib.request.urlopen(request, timeout=45) as response:
                return response.read().decode() if raw else json.load(response)

        try:
            deadline = time.monotonic() + 60
            while not ready.exists():
                assert process.poll() is None, 'Disposable worker exited at startup'
                if time.monotonic() > deadline:
                    raise TimeoutError('Disposable worker startup')
                time.sleep(.1)
            info = json.loads(ready.read_text())
            status = api('status')
            assert not status['error'] and status['active_games'] == 0
            proof['checks'].append('Frozen worker startup with synthetic games, no active engines')
            actual = api('rating-center?category=blitz&offset=500')
            assert actual['offset'] == 0 and actual['items'] == expected['items']
            proof['checks'].append('Page recovery with identical full-precision ratings and confidence intervals')
            actual = api('rating-center?' + urllib.parse.urlencode({'view': 'history', 'category': 'blitz', 'entry': entry, 'versions': 'best'}))
            assert actual == expected_history
            proof['checks'].append('Historical identity retained under best-version display')
            combined = list(csv.DictReader(io.StringIO(api('rating-center?category=all&export=csv', raw=True))))
            for category in ('blitz', 'bullet'):
                separate = {r['Configuration ID']: r for r in csv.DictReader(io.StringIO(api(f'rating-center?category={category}&export=csv', raw=True)))}
                for row in (r for r in combined if r['Category'] == category and r['Configuration ID'] in separate):
                    assert row == separate[row['Configuration ID']]
            proof['checks'].append('All-category CSV matches each individual category')
            api('shutdown', {})
            process.wait(timeout=30)
            assert process.returncode == 0
            assert fingerprint(path) == before
            proof['checks'].append('Official rating evidence, anchors and configurations unchanged after clean shutdown')
            proof['passed'] = True
        finally:
            if process.poll() is None:
                if info:
                    try:
                        api('shutdown', {})
                        process.wait(timeout=30)
                    except Exception:
                        pass
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)
            (folder / 'acceptance.json').write_text(json.dumps(proof, indent=2), encoding='utf-8')
    print(json.dumps(proof, indent=2))


if __name__ == '__main__':
    main()
