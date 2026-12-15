"""Release regressions for large reports, pagination and interrupted reads."""
import asyncio
import csv
import io
import chess
import threading
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer
from arena import engine_readout, report_cache
from arena.reports import opening_report
from arena.report_jobs import ReportJobs
from arena.server import create_app
from arena.store import Store
from arena.tournament_report import render
from test_completed_scale import completed
from test_engine_readout import displayed


def test_opening_export_keeps_only_whole_current_revision(tmp_path):
    async def exercise():
        app = await create_app(tmp_path, 'report-scope')
        db = app['db']
        app['runner'].scheduler.cancel()
        await asyncio.gather(app['runner'].scheduler, return_exceptions=True)
        async with TestClient(TestServer(app), headers={'X-Arena-Token':'report-scope'}) as c:
            for size in (1, 51):
                t = await db.call('create_tournament', 'Test', [{'name':'A'}, {'name':'B'}],
                                  {'cycles':size}, [{'name':str(i),'fen':chess.STARTING_FEN} for i in range(size)])
                tid = t['id']
                endpoint = f'/api/tournaments/{tid}/openings'
                assert (await (await c.get(endpoint)).json())['summary']['games'] == 0
                await db.call('set_state', tid, 'running')
                await db.call('fill_queue', tid, 2*size)
                for i in range(2*size-1):
                    g = await db.call('claim', tid)
                    await db.call('finish', g['aid'], '1-0', 'test')
                page = await (await c.get(endpoint)).json()
                assert len(page['openings']) == min(size, 50)
                assert page['total_openings'] == size
                assert sum(v['complete_pairs'] for v in page['openings']) == size - 1
                with patch('arena.reports.opening_report', wraps=opening_report) as query:
                    for fmt in ('csv','json'):
                        response = await c.get(endpoint + '?export=' + fmt)
                        assert response.status == 200
                        out = (await response.json())['openings'] if fmt=='json' else list(csv.DictReader(io.StringIO(await response.text())))
                        assert len(out) == size and sum(int(x['games']) for x in out) == 2*size-1
                    assert query.call_count == (0 if size==1 else 2)
                last = await db.call('claim', tid)
                await db.call('finish', last['aid'], '0-1', 'test')
                fresh = await (await c.get(endpoint + '?export=json')).json()
                assert fresh['revision'] > page['revision']
                assert fresh['summary']['games'] == 2*size and fresh['summary']['losses'] == 1
                assert sum(v['complete_pairs'] for v in fresh['openings']) == size
                assert len((await (await c.get(endpoint)).json())['openings']) == min(size, 50)
    asyncio.run(exercise())


def test_unpaired_colors_and_empty_page(tmp_path):
    s = Store(tmp_path)
    try:
        tid = s.create_tournament('Odd', [{'name':'One'}, {'name':'Two'}],
                                  {'paired':False,'cycles':5})['id']
        s.set_state(tid, 'running')
        s.fill_queue(tid, 5)
        expected = [[0,0,0],[0,0,0]]
        for k, result in enumerate(('1-0','0-1','1/2-1/2','0-1','1-0')):
            g = s.claim(tid)
            score = ('1-0','1/2-1/2','0-1').index(result)
            expected[g['white']][score if g['white']==0 else 2-score] += 1
            s.finish(g['aid'], result, 'test')
        report = opening_report(s.path, tid, slot=0)
        assert report['openings'][0]['complete_pairs'] is None
        assert report['summary']['games'] == 5
        for color in report['colors']:
            assert [color[k] for k in ('wins','draws','losses')] == expected[int(color['color']=='Black')]
        empty = opening_report(s.path, tid, 0, offset=50)
        assert empty['openings'] == [] and empty['summary'] == report['summary']
    finally:
        s.close()


def test_full_readout_satisfies_first_fifty_on_same_revision(tmp_path):
    s = Store(tmp_path)
    try:
        tid = s.create_tournament('Wide', [{'name':f'Player {i:03}'} for i in range(52)],
                                  {'format':'round_robin','cycles':1})['id']
        s.set_state(tid,'running')
        s.fill_queue(tid,12)
        for i in range(12):
            g=s.claim(tid)
            s.finish(g['aid'], '1/2-1/2', 'fixture')
        s.execute("UPDATE tournaments SET state='completed' WHERE id=?", (tid,))
        full = render(s.path, tid, all_engines=True, technical=True)
        assert 'All 52 participants' in full
        with patch('arena.engine_readout.collect', side_effect=AssertionError('Duplicate scan')):
            top = render(s.path, tid, technical=True)
            assert 'First 50 of 52 participants' in top and 'Engine technical overview' in top
        s.execute("UPDATE tournaments SET note='new revision' WHERE id=?", (tid,))
        with patch('arena.engine_readout.collect', wraps=engine_readout.collect) as scan:
            assert 'new revision' in render(s.path, tid, technical=True)
            assert scan.call_count == 1
    finally:
        s.close()


def test_corruption_and_wrong_entry_are_rebuilt(tmp_path):
    s = Store(tmp_path)
    try:
        tid = completed(s)
        first = render(s.path, tid)
        html = next((tmp_path/'report-cache').glob('*.html'))
        metrics = next((tmp_path/'report-cache').glob('*.metrics'))
        assert first.endswith('</body></html>')
        wrong = 'b'*64
        (html.parent/(wrong + '.html')).write_bytes(html.read_bytes())
        assert report_cache.read(s.path,wrong) is None
        html.write_bytes(html.read_bytes().replace(b'Completed stress fixture',b'WRONG REPORT'))
        metrics.write_bytes(metrics.read_bytes().replace(b'"games": 2',b'"games": 7'))
        with patch('arena.engine_readout.collect', wraps=engine_readout.collect) as scan:
            text = render(s.path, tid)
            assert 'WRONG REPORT' not in text and 'Completed stress fixture' in text
            assert scan.call_count == 1
        report_cache.clear(tmp_path)
        assert not list(html.parent.iterdir())
    finally:
        s.close()


def test_progress_counts_only_selected_games_and_each_once(tmp_path):
    s = Store(tmp_path)
    try:
        t = s.create_tournament('Progress', [{'name':x} for x in 'ABCD'],
                                {'format':'round_robin','cycles':1})
        tid=t['id']
        s.set_state(tid, 'running')
        s.fill_queue(tid, 12)
        while g:=s.claim(tid):
            s.finish(g['aid'], '0-1', 'fixture')
        values=[]
        with patch.object(engine_readout,'progress',lambda n,total:values.append((n,total))):
            engine_readout.collect(s,tid,t['settings'],displayed(s,tid)[:2],[])
        assert values == [(0,10),(10,10)]
    finally:
        s.close()


def test_cancel_while_message_in_flight_is_final():
    async def check():
        jobs=ReportJobs()
        release=threading.Event()
        loop=asyncio.get_running_loop()
        waiting=asyncio.Event()

        class Pipe:
            def poll(self, timeout):return True
            def recv(self):
                loop.call_soon_threadsafe(waiting.set)
                assert release.wait(10)
                return dict(state='complete',html='late')
            def close(self):pass

        class Process:
            def is_alive(self):return not release.is_set()
            def terminate(self):release.set()
            def join(self, timeout):pass

        job=jobs.jobs['test']=dict(process=Process(),pipe=Pipe(),state='running')
        job['task']=asyncio.create_task(jobs._watch(job))
        await asyncio.wait_for(waiting.wait(),10)
        await asyncio.wait_for(jobs.cancel('test'),10)
        assert job['state']=='cancelled' and 'html' not in job
    asyncio.run(check())


def test_read_only_views_share_committed_rows_during_open_write(tmp_path):
    from arena.rating_center import sources
    from arena.standings import read_committed, read_opponents, read_snapshot
    from arena.reliability import read_page
    s = Store(tmp_path)
    try:
        tid=completed(s)
        prior = s.h2h_page(tid,0)
        original = sources(s,'main')
        assert original['items'][0]['games']==2
        with s.tx():
            s.db.execute("UPDATE participants SET profile=json_set(profile,'$.name','Pending') WHERE tid=?", (tid,))
            s.db.execute("UPDATE tournaments SET name='Uncommitted' WHERE id=?", (tid,))
            assert read_committed(s.path, sources, 'main') == original
            assert read_opponents(s.path,tid,0) == prior
            assert read_page(s.path,tid,0)['name'] == 'A'
            assert read_snapshot(s.path,tid)['name']=='Completed stress fixture'
        assert read_committed(s.path, sources, 'main')['items'][0]['name']=='Uncommitted'
        assert read_opponents(s.path,tid,0)['selected']['name']=='Pending'
        assert read_page(s.path,tid,0)['name']=='Pending'
        assert read_snapshot(s.path,tid)['name']=='Uncommitted'
    finally:
        s.close()


def test_report_progress_counts_official_game_rows(tmp_path):
    from arena import report_ledger
    s=Store(tmp_path)
    try:
        tid=completed(s)
        stages=[]
        with patch.object(report_ledger, 'progress', lambda n,m:stages.append(('official',n,m))), \
             patch.object(engine_readout, 'progress', lambda n,m:stages.append(('moves',n,m))):
            render(s.path,tid,technical=True)
        assert stages==[('official',0,2),('official',2,2),('moves',0,2),('moves',2,2)]
    finally:
        s.close()
