from contextlib import closing
import io
import json
import random
import struct
from unittest.mock import patch

import pytest

from arena import record_codec as codec, transcript
from arena.game_archive import find
from arena.log_storage import read
from arena.store import Store
from test_game_archive import create


def lines(seed,n):
    rand=random.Random(seed)
    candidates=['< info ','< info pv a7a8Q  b7b8n','< info depth 12 score cp -0041 pv  a7a8n  ',
                '< info score mate -1 pv a8b8 pv c4c5','< info string café \t棋  info ',
                'stderr failed: something is wrong','> position fen 8/8/8/8/8/8/8/8',
                '< info   time 100 wdl 200 500 300 pv ','< info depth   0001',
                '< info café  mate \t" ⏱ ⌚  ♞  /\\','< info a b c d e f g\nh i',
                '< info ' + 'x '*99,'< info '+' '.join('n' for _ in range(42))]
    for i in range(n):
        text=rand.choice(candidates)
        if rand.random()<.32:
            text='< info depth '+str(rand.randrange(64))+' seldepth 18 time '+str(rand.randrange(901))+' score cp -3 pv e2e4 e7e5'
        yield ((1<<49)+i+i//53,text,123456789.125+(i//40)*.135)


@pytest.mark.parametrize('n',[0,1,159,160,1024,12288,32769])
def test_diagnostic_exact_whitespace_order_and_both_directions(n):
    data=list(lines(18,n))
    frames=list(codec.log_frames(data));buf=b''.join(frames)
    assert list(codec.log_rows(io.BytesIO(buf),0,len(buf)))==data
    assert list(codec.log_rows(io.BytesIO(buf),0,len(buf),True))==data[::-1]
    if n>=160:
        assert next(codec.frames(io.BytesIO(buf),0,len(buf),b'L')).startswith(transcript.MAGIC)


def test_null_character_and_nonsearch_data_remain_literal():
    raw=list(lines(23,900))
    raw.insert(3,(17,'< info escaped\x00bytes',1.0123))
    data=b''.join(codec.log_frames(raw))
    assert next(codec.frames(io.BytesIO(data),0,len(data),b'L')).startswith(b'[')
    assert list(codec.log_rows(io.BytesIO(data),0,len(data)))==raw
    assert transcript.pack([[1,12.5,['plain']*1000]],1000) is None


@pytest.mark.parametrize('kind',['no-pv','all-pv','empty','many-runs'])
def test_homogeneous_lanes_and_empty_tail(kind):
    text={'no-pv':'< info depth 55 seldepth 64','all-pv':'< info nodes 0 pv ',
          'empty':'< info ','many-runs':'< info pv K!'}[kind]
    runs=[[1,1.25,[text]*500]] if kind!='many-runs' else [[j,1.34+j,[text]] for j in range(500)]
    packed=transcript.pack(runs,500)
    assert packed and transcript.unpack(packed)==runs
    bads=[packed[:8],packed+b'\0extra',transcript.HEADER.pack(transcript.MAGIC,10,12289)+packed[13:]]
    for bad in bads:
        frame=codec._frame(b'L',bad)
        with pytest.raises(codec.BadRecord):
            list(codec.log_rows(io.BytesIO(frame),0,len(frame)))


def test_stored_log_query_and_lossless_zlib_fallback(tmp_path):
    with patch.object(codec,'zstd',None),closing(Store(tmp_path)) as s:
        tid=create(s)
        g=s.claim(tid)
        raw=[v[1] for v in lines(190,13300)]
        s.log(g['aid'],raw)
        s.finish(g['aid'],'1-0','fixture')
        assert [t for _,t,_ in find(s.db,g['aid']).logs()]==raw
        assert [r['line'] for r in read(s.db,g['aid'],300,True)]==raw[::-1][:300]
        s.set_state(tid,'paused')
        s.backup()
    with closing(Store(tmp_path)) as s:
        assert [t for _,t,_ in find(s.db,g['aid']).logs()]==raw
