"""Export the stored testing scoresheets without regenerating all SAN strings."""
import asyncio
import gzip
import contextlib
from unittest.mock import patch

import pytest
from aiohttp.test_utils import TestClient,TestServer

from arena.pgn_export import RecordedPgnReader,preview
from arena.record_codec import BadRecord
from arena.server import create_app
from arena.store import Store
from test_game_archive import create,play


def read(path,tid):
    with contextlib.closing(RecordedPgnReader(path,tid)) as reader:
        chunks=[]
        while chunk:=reader.chunk():chunks.append(chunk)
        return b''.join(chunks)


@pytest.mark.parametrize('mode',['classic','archive','lean'])
def test_snapshot_current_attempts_only_across_replacements(tmp_path,mode):
    with contextlib.closing(Store(tmp_path)) as s:
        tid=create(s,mode,cycles=3)
        a=play(s,tid)
        b=play(s,tid)
        c=play(s,tid)
        s.set_state(tid,'paused')
        before=(tmp_path/'games.pgn').read_bytes()
        assert read(s.path,tid)==before
        with contextlib.closing(RecordedPgnReader(s.path,tid)) as reader:
            s.requeue(tid,[a['id']],mode='replacement')
            s.set_state(tid,'running')
            replacement=play(s,tid,'timeout','0-1')
            assert replacement['id']==a['id']
            s.set_state(tid,'paused')
            assert reader.chunk()==before and reader.games==3
            assert not reader.chunk()
        recorded=read(s.path,tid)
        assert a['aid'].encode() not in recorded
        assert recorded.count(b'[AttemptId ') == 3
        assert recorded.index(replacement['aid'].encode())<recorded.index(b['aid'].encode())<recorded.index(c['aid'].encode())
        s.requeue(tid,[a['id']],mode='diagnostic')
        s.set_state(tid,'running')
        play(s,tid,'timeout','0-1')
        s.set_state(tid,'paused')
        assert read(s.path,tid)==recorded
        sample=preview(s.path,tid,{'preset':'recorded'})
        assert sample['game_number']==1 and recorded.startswith(sample['pgn'].encode())
        assert 'AttemptId' in sample['headers']
        with s.tx():s.db.execute('delete from outbox where aid=?',(c['aid'],))
        with pytest.raises(BadRecord,match='Missing'):read(s.path,tid)


def test_streamed_fast_gzip_and_normal_export(tmp_path):
    with contextlib.closing(Store(tmp_path)) as s:
        tid=create(s,cycles=2)
        for _ in range(4):play(s,tid)
        s.set_state(tid,'paused')
        recorded=(tmp_path/'games.pgn').read_bytes()
    async def run():
        app=await create_app(tmp_path,'fast-pgn')
        async with TestClient(TestServer(app),headers={'X-Arena-Token':'fast-pgn'}) as client:
            url=f'/api/export/{tid}/pgn?'
            with patch('arena.pgn_export.render_attempt',side_effect=AssertionError('Unnecessary replay')):
                sample=await client.post(f'/api/tournaments/{tid}/pgn-preview',json={'preset':'recorded'})
                assert recorded.startswith((await sample.json())['pgn'].encode())
                assert (await client.get(url+'preset=recorded&event=x')).status==400
                assert (await client.get(url+'preset=recorded&roster_revision=1')).status==400
                plain=await client.get(url+'preset=recorded')
                assert plain.status==200 and await plain.read()==recorded
                zipped=await client.get(url+'preset=recorded&filetype=pgn.gz')
                assert zipped.status==200 and zipped.content_type=='application/gzip'
                assert gzip.decompress(await zipped.read())==recorded
            clean=await client.get(url+'preset=clean&filetype=pgn.gz')
            headers=gzip.decompress(await clean.read())
            assert b'[AttemptId ' not in headers and headers.count(b'[Event ') == 4
    asyncio.run(run())
