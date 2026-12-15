"""Cross-validate the standalone scale-proof checker on portable fixture data."""
import io
import json
import struct
import zlib

import pytest
import zstandard

from scripts import verify_scale_records as check


@pytest.mark.parametrize('codec', [b'S', b'Z'])
def test_record_checker_rejects_corrupt_data(codec):
    data = b'[[1,"e2e4"]]'
    body = (zstandard.ZstdCompressor().compress(data) if codec == b'S' else zlib.compress(data))
    prefix = struct.pack('<2sccIII', b'A1', b'M', codec, len(body), len(data), zlib.crc32(data))
    block = prefix + body + struct.pack('<I', len(body) + 20)

    def read(record, tag=b'M'):
        return list(check.blocks(io.BytesIO(record), tag, len(record), zstandard.ZstdDecompressor()))

    assert read(block) == [data]
    for damaged in [block[:-1], block[:-4] + bytes(4), block[:12] + bytes(4) + block[16:]]:
        with pytest.raises(AssertionError):
            read(damaged)
    with pytest.raises(AssertionError):
        read(block, b'L')


def test_record_checker_distinguishes_mover_scores_from_white_scores():
    line = next(check.expected_games())
    last = [0., 0.]
    times = [1., 1.]
    rows = []
    for ply, uci, san, fen, score in line.moves:
        mover = (ply - 1) % 2
        elapsed = ply / 1024.
        last[mover] = elapsed
        times[mover] -= elapsed
        clocks = {
            color: dict(remaining=times[i], elapsed=last[i], moves=(ply+1-i)//2,
                        control=dict(kind='fischer', increment=0, seconds=1))
            for i, color in enumerate(('white', 'black'))
        }
        stats = dict(pv=uci, depth=ply, cp=score if not mover else -score, time=1, nodes=20, nps=20000)
        rows.append([ply, uci, san, fen, elapsed, json.dumps(clocks), json.dumps(stats)])

    def commands():
        return check.check_clocks_and_moves([json.dumps(list(zip(*rows)))], line, rows[-1][5])

    assert len(commands()) == 4
    assert commands()[0] == '> go wtime 1000 btime 1000 winc 0 binc 0'
    assert commands()[2] == '> go wtime 999 btime 998 winc 0 binc 0'
    original = rows[1][6]
    rows[1][6] = json.dumps(json.loads(original) | {'cp': 10})
    with pytest.raises(AssertionError):
        commands()
    rows[1][6] = original
    rows[2][4] += .01
    with pytest.raises(AssertionError):
        commands()


def test_record_checker_rejects_unmarked_or_live_data(tmp_path):
    with pytest.raises(ValueError, match='completed UCI'):
        check.verify(tmp_path)
    params = dict(games=600, settings=dict(recording_mode='archive'))
    (tmp_path/'packaged-scale.json').write_text(json.dumps(params), encoding='utf-8')
    (tmp_path/'verified.json').write_text('{"games":600}', encoding='utf-8')
    (tmp_path/'arena.sqlite3-wal').write_bytes(b'x')
    with pytest.raises(ValueError, match='checkpointed'):
        check.verify(tmp_path)
    assert not (tmp_path/'arena.sqlite3').exists()
