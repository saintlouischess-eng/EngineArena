"""Operator-visible checks and independent, resumable workspace copies."""
import asyncio
from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3
import subprocess
import sys
import threading
from unittest.mock import patch

from aiohttp.test_utils import TestClient,TestServer
import pytest

from arena.server import create_app
from arena.copy_service import verify_folder
from arena.compact_copy import convert,offline_lock,MARKER
from arena.record_codec import BadRecord
from arena.store import Store
from test_compact_copy import make_source


def test_full_copy_command_respects_open_workspace_and_no_external_output(tmp_path):
    source=tmp_path/'Original';dest=tmp_path/'Compact'
    games,_,_=make_source(source)
    external=tmp_path/'external-bound.pgn'
    external.write_text('no change')
    svg=source/'pieces'/('custom-'+'a'*32)/'wK.svg'
    pgn=source/'PlayerArena'/'PGN'/('b'*32+'.pgn')
    for f in (svg,pgn):
        f.parent.mkdir(parents=True)
        f.write_text('original data')
    with closing(Store(source)) as s:
        with pytest.raises(ValueError,match='Close the original'):
            with offline_lock(source):
                pass
        with s.tx():
            s.db.execute('INSERT INTO pgn_targets VALUES(?,?)',(str(external),'testing'))
            s.db.execute('INSERT INTO pgn_links VALUES(?,?)',(games[0]['tid'],str(external)))
            s.db.execute("INSERT OR REPLACE INTO preferences VALUES('player',?)",
                         (json.dumps({'pgn_folder':str(tmp_path),'name':'Chess'}),))
    proc=subprocess.run([sys.executable,'worker.py','--data',str(source),'--compact-copy',str(dest),
                         '--copy-workers','2'],cwd=Path(__file__).resolve().parents[1],
                         capture_output=True,timeout=60)
    assert proc.returncode==0,proc.stderr
    assert (dest/svg.relative_to(source)).read_text()=='original data'
    assert (dest/pgn.relative_to(source)).read_text()=='original data'
    with closing(Store(dest)) as s:
        assert s.player_call('settings')['pgn_folder']==''
        assert not s.one('SELECT 1 FROM pgn_links')
        assert not s.one('SELECT 1 FROM pgn_targets')
        assert json.loads(s.one("SELECT body FROM preferences WHERE name='disconnected_pgn_links'")['body'])[0]['path']==str(external)
    with closing(Store(source)) as s:
        assert s.player_call('settings')['pgn_folder']==str(tmp_path)
        assert s.one('SELECT 1 FROM pgn_links')
    assert external.read_text()=='no change'


def test_workspace_audit_reads_without_repair_and_fails_closed(tmp_path):
    source=tmp_path/'orig';dest=tmp_path/'safe'
    make_source(source)
    convert(source,dest,workers=1)
    paths=list((dest/'records').glob('*.eag'))
    def verify():
        return verify_folder(dest,lambda **v:None,threading.Event())
    before=verify()
    assert before['verified_databases']==2
    assert before['verified_archives']==len(paths)*2
    assert before['archived_attempts']==4
    target=paths[0]
    old=target.read_bytes()
    with target.open('r+b') as f:
        f.seek(len(old)-5)
        f.write(bytes([old[-5]^1]))
    with pytest.raises(BadRecord):
        verify()
    assert old!=target.read_bytes()
    with closing(Store(dest)) as s:
        assert s.warning and not s.failure
    assert target.read_bytes()==old


def test_storage_api_preflight_cancel_and_fresh_destination(tmp_path):
    async def check():
        src=tmp_path/'original';dst=tmp_path/'new copy'
        make_source(src)
        app=await create_app(src,'local-test')
        runner=app['runner']
        async with TestClient(TestServer(app),headers={'X-Arena-Token':'local-test'}) as client:
            async def info():
                return await (await client.get('/api/storage')).json()
            bad=await client.post('/api/storage',json={'action':'compact','destination':str(src)})
            assert bad.status==400
            value=await info()
            assert value['workspace_folder']==str(src)
            assert value['copy_suggestion']==str(src)+'-Compact'
            requested=threading.Event()
            def wait_for_stop(*a,**kw):
                requested.set()
                for _ in range(800):
                    if kw['cancel']():
                        raise InterruptedError()
                    threading.Event().wait(.01)
                raise AssertionError('Stop request was not processed.')
            body={'action':'compact','destination':str(dst)}
            with patch('arena.compact_copy.convert',wait_for_stop):
                assert (await client.post('/api/storage',json=body)).status==200
                assert await asyncio.to_thread(requested.wait,3)
                assert (await info())['maintenance']['busy']
                assert (await client.post('/api/preferences',json={'language':'en'})).status==400
                assert (await client.post('/api/storage',json={'action':'optimize'})).status==400
                assert (await client.post('/api/storage',json={'action':'stop'})).status==200
                await asyncio.wait_for(runner.storage_task,4)
                assert (await info())['maintenance']['stopped']
            assert (await client.post('/api/storage',json=body)).status==200
            await asyncio.wait_for(runner.storage_task,60)
            value=await info()
            assert not value['maintenance']['busy']
            assert not value['maintenance']['error'],value['maintenance']
            assert value['last_copy']==str(dst)
            assert value['maintenance']['report']['counts']['attempts']==4
            assert not (dst/MARKER).exists()
            assert (await client.post('/api/storage',json=body)).status==400
            assert (await client.post('/api/storage',json={'action':'verify'})).status==200
            await asyncio.wait_for(runner.storage_task,10)
            data=(await info())['maintenance']
            assert data['report']['verified_databases']>=1 and not data['error'],data
    asyncio.run(check())


def test_staged_hardlinks_cannot_rewrite_original(tmp_path):
    src=tmp_path/'src';dst=tmp_path/'out'
    make_source(src)
    with pytest.raises(InterruptedError):
        convert(src,dst,workers=1,cancel=lambda:True)
    stage=tmp_path/'out.ea-building'
    name=stage/'games.pgn'
    name.unlink(missing_ok=True)
    before=(src/'games.pgn').read_bytes()
    try:
        os.link(src/'games.pgn',name)
    except OSError:
        pytest.skip('Workspace volume does not support hardlinks')
    with pytest.raises(ValueError,match='linked file'):
        convert(src,dst,workers=1)
    assert before==(src/'games.pgn').read_bytes()
