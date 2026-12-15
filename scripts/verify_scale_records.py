"""Independently audit a closed UCI scale proof without importing Arena.

The UCI peers must have played the supplied three-position fixture without
interruptions. This checker reads the archive, PGN and SQLite formats directly.
It neither runs an engine nor opens a workspace for writing.
"""
from __future__ import annotations

import argparse
from collections import Counter, OrderedDict
from array import array
from contextlib import closing, ExitStack
from dataclasses import dataclass
import hashlib
import itertools
import json
from pathlib import Path
import re
import sqlite3
import struct
import sys
import time
import zlib

import chess
import zstandard

TAGS = re.compile(rb'^\[([A-Za-z0-9]+) "([^"]*)"\]$', re.M)
NOTES = re.compile(r'\{[^}]*\}')
HEX_ID = re.compile('[0-9a-f]{32}')
# A single fixture game has at most eight played half-moves.
MAX_PART = 1024 * 1024


@dataclass(frozen=True)
class Line:
    name: str
    initial: str
    moves: list[tuple]
    text: list[str]
    positions: list[str]
    result: str
    reason: str


def expected_games():
    """Solve the expected transcript from SAN, independently of the peer's UCI list."""
    patterns = [
        ('Fool', '', 'f3 e5 g4 Qh4#', '0-1'),
        ('Scholar', 'e4 e5', 'Bc4 Nc6 Qh5 Nf6 Qxf7#', '1-0'),
        ('Repetition', 'd4 d5', 'Nf3 Nf6 Ng1 Ng8 Nf3 Nf6 Ng1 Ng8', '1/2-1/2'),
    ]
    for name, opening, san, result in patterns:
        board = chess.Board()
        for token in opening.split():
            board.push_san(token)
        initial = board.fen()
        steps, tokens, positions = [], [], []
        for ply, token in enumerate(san.split(), 1):
            suffix = ' moves ' + ' '.join(x[1] for x in steps) if steps else ''
            positions.append('> position fen ' + initial + suffix)
            tokens.extend([str(board.fullmove_number) + ('.' if board.turn else '...'), token])
            move = board.parse_san(token)
            assert move in board.legal_moves and board.san(move) == token
            board.push(move)
            cp = 0 if name == 'Repetition' else (ply - 1) * 10
            steps.append((ply, move.uci(), token, board.fen(), cp))
        assert board.result(claim_draw=True) == result
        assert board.is_repetition(3) if name == 'Repetition' else board.is_checkmate()
        reason = 'threefold_repetition' if name == 'Repetition' else 'checkmate'
        yield Line(name, initial, steps, tokens + [result], positions, result, reason)


def blocks(f, tag, end, decoder):
    while f.tell() < end:
        magic, section, codec, size, plain, checksum = struct.unpack('<2sccIII', f.read(16))
        assert magic == b'A1' and section == tag and codec in (b'S', b'Z')
        assert 0 < plain <= MAX_PART and 0 < size <= MAX_PART
        assert f.tell() + size + 4 <= end
        data = f.read(size)
        assert len(data) == size and struct.unpack('<I', f.read(4))[0] == size + 20
        if codec == b'S':
            n = zstandard.frame_content_size(data)
            assert n in (-1, plain)
            decoded = decoder.decompress(data, max_output_size=plain, allow_extra_data=False)
        else:
            stream = zlib.decompressobj()
            decoded = stream.decompress(data, plain + 1)
            assert stream.eof and not stream.unused_data
        assert len(decoded) == plain and zlib.crc32(decoded) == checksum
        yield decoded
    assert f.tell() == end


def messages(raw):
    """Expand literal and column-compressed engine log lines."""
    if raw[:5] != b'EAUL\x01':
        for _, _, group in json.loads(raw):
            yield from group
        return
    size, n = struct.unpack_from('<II', raw, 5)
    assert 13 + size + n <= len(raw)
    groups = json.loads(raw[13:13 + size])
    assert sum(k for _, _, k in groups) == n
    tags = raw[13 + size:13 + size + n]
    values = iter(raw[13 + size + n:].decode().split('\0'))
    literals = iter([next(values) for key in tags if not key])
    variations = iter([next(values) for key in tags if key & 1])
    rows = {}
    for width in sorted({x // 2 for x in tags if x}):
        count = sum(x // 2 == width for x in tags)
        cols = [list(itertools.islice(values, count)) for _ in range(width)]
        rows[width] = iter(zip(*cols, strict=True))
    assert next(values, None) is None
    for key in tags:
        if key == 0:
            yield next(literals)
        else:
            suffix = ' pv ' + next(variations) if key & 1 else ''
            yield '< info ' + ' '.join(next(rows[key // 2])) + suffix


def check_clocks_and_moves(parts, line, final):
    remaining, spent = [1., 1.], [0., 0.]
    commands = []
    for raw in parts:
        cols = json.loads(raw)
        assert len(cols) == 7
        for ply, uci, san, fen, seconds, clocks, info in zip(*cols, strict=True):
            count = len(commands)
            expected = line.moves[count]
            assert (ply, uci, san, fen) == expected[:4]
            side = count % 2
            assert 0 <= seconds <= remaining[side]
            ms = [max(1, round(1000 * t)) for t in remaining]
            commands.append(f'> go wtime {ms[0]} btime {ms[1]} winc 0 binc 0')
            stats = json.loads(info)
            assert stats['pv'] == uci and stats['depth'] == ply
            # Protocol values are mover-relative. The stored score is White-relative.
            assert stats['cp'] == expected[4] * (-1 if side else 1)
            assert (stats['time'], stats['nodes'], stats['nps']) == (1, 20, 20000)
            remaining[side] -= seconds
            # Each elapsed field is that color's most recent thinking time.
            spent[side] = seconds
            state = json.loads(clocks)
            for x, color in enumerate(('white', 'black')):
                v = state[color]
                assert v['remaining'] == remaining[x] and v['elapsed'] == spent[x]
                assert v['moves'] == (ply + 1 - x) // 2
                c = v['control']
                assert (c['kind'], c['increment'], c['seconds']) == ('fischer', 0, 1)
    assert len(commands) == len(line.moves) and json.loads(final) == state
    return commands


def check_protocol(text, line, commands, reused):
    assert [m for m in text if m.startswith('> position ')] == line.positions
    assert [m for m in text if m.startswith('> go ')] == commands
    assert [m[11:] for m in text if m.startswith('< bestmove ')] == [m[1] for m in line.moves]
    assert [m for m in text if m.startswith('< info ')] == [
        f'< info depth {p} score cp {cp} nodes 20 time 1 nps 20000 pv {move}'
        for p, move, _, _, cp in line.moves
    ]
    assert text.count('> ucinewgame') == text.count('< readyok') == 2
    assert text.count('> setoption name Clear Hash') == reused


OFFICIAL = """
SELECT g.number, g.id, g.pair_no, g.leg, g.white, g.black, a.id, a.clocks,
       a.result, a.reason, x.archive, x.start, x.after_pgn, x.after_moves, x.stop,
       x.plies, x.lines, x.omitted, r.white, r.black, r.conditions, w.evidence, b.evidence,
       json_extract(g.opening,'$.fen'), json_extract(g.opening,'$.selection')
FROM outbox o
CROSS JOIN attempts a ON o.aid=a.id
CROSS JOIN games g ON g.id=a.gid AND g.official=a.id AND NOT g.invalid AND g.state='completed'
CROSS JOIN game_records x ON x.aid=a.id
CROSS JOIN rc_games r ON r.pool='main' AND r.gid=g.id AND r.aid=a.id AND r.leg=g.leg
   AND r.pair_no=g.pair_no AND r.paired AND r.tid=g.tid AND r.result=a.result AND r.reason=a.reason
CROSS JOIN attempt_engines w ON w.aid=a.id AND w.side='white'
CROSS JOIN attempt_engines b ON b.aid=a.id AND b.side='black'
WHERE o.stream='games' AND o.pgn IS NULL AND a.ended IS NOT NULL AND a.seq=1
ORDER BY o.id
"""


class Audit:
    def __init__(self, db, folder, num, reuse_allowed, entrants):
        self.folder = folder
        self.n = num
        self.seen = bytearray(num)
        self.entrants = entrants
        self.legs = array('I', [0]) * (num // 2)
        self.matchups = Counter()
        self.plans = list(expected_games())
        self.ctx = zstandard.ZstdDecompressor()
        self.totals, self.results = Counter(), Counter()
        self.ratings, self.conditions = {}, set()
        self.digest = hashlib.sha256()
        self.handles = OrderedDict()
        self.archives, self.records = {}, {}
        assert db.execute('PRAGMA quick_check').fetchall() == [('ok',)]
        assert db.execute('PRAGMA foreign_key_check').fetchone() is None
        for t in ('games', 'attempts', 'outbox', 'rc_games', 'game_records', 'attempt_engines'):
            expect = num * 2 if t == 'attempt_engines' else num
            assert db.execute('SELECT count(*) FROM ' + t).fetchone()[0] == expect, t
        self.evidence = {k: json.loads(v) for k, v in db.execute('SELECT id,body FROM engine_evidence')}
        (self.tid, state, total, raw), = db.execute('SELECT id,state,total,settings FROM tournaments')
        assert HEX_ID.fullmatch(self.tid) and state == 'completed' and total == num
        settings = json.loads(raw)
        assert settings['paired'] and settings['format'] == ('match' if entrants == 2 else 'round_robin')
        assert settings['cycles'] * entrants * (entrants - 1) == num
        assert settings['recording_mode'] == 'archive' and not settings['ponder']
        assert settings['overhead'] == settings['tolerance'] == 0
        assert bool(settings.get('reuse_engines')) == reuse_allowed
        self.reuse_allowed = reuse_allowed
        clock = settings['time_control']
        assert clock['kind'] == 'fischer' and clock['increment'] == 0 and clock['seconds'] == 1
        for key, size, digest, games, plies, logs, omitted in db.execute(
            'SELECT id,size,digest,attempts,plies,log_lines,omitted FROM game_archives'
        ):
            assert HEX_ID.fullmatch(key) and not omitted
            f = folder / 'records' / (self.tid + '-' + key + '.eag')
            assert f.resolve(strict=True).is_relative_to(folder)
            assert f.stat().st_size == size
            with f.open('rb') as stream:
                assert hashlib.file_digest(stream, 'sha256').digest() == digest
                stream.seek(0)
                assert stream.read(40) == b'EA-PACK\x01' + bytes.fromhex(self.tid + key)
            self.archives[key] = (f, size, games, plies, logs)
            self.records[key] = [0, 0, 0]
        assert len(self.archives) == len(list((folder / 'records').glob('*.eag')))
        self.totals['archives'] = len(self.archives)

    def handle(self, key):
        if key in self.handles:
            self.handles.move_to_end(key)
        else:
            if len(self.handles) >= 8:
                self.handles.popitem(last=False)[1].close()
            self.handles[key] = self.archives[key][0].open('rb')
        return self.handles[key]

    def close(self):
        for f in self.handles.values():
            f.close()

    def one(self, row, journal):
        (number, gid, pair, leg, white, black, aid, clocks, result, reason, key, start, p, m,
         end, plies, lines, omitted, wr, br, conditions, we, be, fen, selection) = row
        assert 0 <= number < self.n and not self.seen[number]
        self.seen[number] = 1
        assert (pair, leg) == divmod(number, 2)
        assert 0 <= white < self.entrants and 0 <= black < self.entrants and white != black
        if self.entrants == 2:
            assert (white, black) == (leg, 1 - leg)
        sides = (black, white) if leg else (white, black)
        code = 1 + self.entrants * sides[0] + sides[1]
        if self.legs[pair]:
            assert self.legs[pair] == code
            self.matchups[min(sides), max(sides)] += 1
        else:
            self.legs[pair] = code
        assert not omitted and selection == pair % 3
        line = self.plans[selection]
        assert (fen, result, reason, plies) == (line.initial, line.result, line.reason, len(line.moves))
        assert self.ratings.setdefault(white, wr) == wr and self.ratings.setdefault(black, br) == br and wr != br
        self.conditions.add(conditions)
        f = self.handle(key)
        assert 40 <= start < p < m <= end <= self.archives[key][1]
        assert end - start <= MAX_PART
        f.seek(start)
        assert f.read(20) == b'GAME' + hashlib.sha256(aid.encode()).digest()[:16]
        pgn = b''.join(blocks(f, b'P', p, self.ctx))
        assert pgn == journal.read(len(pgn))
        self.digest.update(pgn)
        header, moves = pgn.split(b'\n\n', 1)
        tags = {k.decode(): v.decode() for k, v in TAGS.findall(header)}
        wanted = {
            'GameId': gid, 'AttemptId': aid, 'TournamentId': self.tid, 'Result': result,
            'WhiteRatingConfiguration': wr, 'BlackRatingConfiguration': br, 'TimeControl': '1+0',
            'Opening': line.name, 'OpeningPair': str(pair), 'OpeningLeg': str(leg),
            'PlyCount': str(plies), 'TerminationDetails': reason.replace('_', ' '),
            'GameNumber': str(number + 1), 'Attempt': '1', 'AttemptMode': 'original',
            'WhiteThreads': '1', 'BlackThreads': '1', 'WhiteHashMB': '1', 'BlackHashMB': '1',
        }
        if selection:
            wanted['FEN'] = fen
        reused = 0
        for color, idx, token in [('White', white, we), ('Black', black, be)]:
            entry = self.evidence[token]
            assert entry['identity']['name'] == f'Scale Fixture {idx + 1}'
            assert entry['options'] == {'Hash': 1, 'Threads': 1}
            wanted[color] = f'Fixture {idx + 1}'
            use = entry.get('process_reused', False)
            assert self.reuse_allowed or not use
            if color + 'Process' in tags:
                wanted[color + 'Process'] = 'Reused, Clear Hash' if use else 'Fresh'
            reused += int(use)
        for k, v in wanted.items():
            assert tags[k] == v, k
        assert NOTES.sub('', moves.decode()).split() == line.text
        commands = check_clocks_and_moves(blocks(f, b'M', m, self.ctx), line, clocks)
        text = [msg for part in blocks(f, b'L', end, self.ctx) for msg in messages(part)]
        assert len(text) == lines and f.tell() == end
        check_protocol(text, line, commands, reused)
        parts = self.records[key]
        parts[0] += 1
        parts[1] += plies
        parts[2] += lines
        self.results[result] += 1
        self.totals['games'] += 1
        self.totals['plies'] += plies
        self.totals['log_lines'] += lines
        self.totals['process_reuses'] += reused
        self.totals['process_starts'] += 2 - reused

    def finish(self, journal):
        assert not journal.read(1)
        assert all(self.seen) and len(self.ratings) == self.entrants and len(self.conditions) == 1
        assert len(set(self.ratings.values())) == self.entrants
        assert len(self.matchups) == self.entrants * (self.entrants - 1) // 2
        cycles = self.n // (self.entrants * (self.entrants - 1))
        assert all(cnt == cycles for cnt in self.matchups.values())
        assert len(self.results) == 3 and all(k == self.n // 3 for k in self.results.values())
        assert self.totals['plies'] == 17 * (self.n // 3)
        for key, item in self.records.items():
            assert tuple(item) == self.archives[key][2:]
        return dict(self.totals, pairs=self.n // 2, outcomes=dict(self.results), pgn_sha256=self.digest.hexdigest(),
                    identities=self.entrants, matchups=len(self.matchups), cycles=cycles)


def verify(folder):
    if not __debug__:
        raise ValueError('This check requires assertions. Run Python without -O.')
    folder = Path(folder).resolve(strict=True)
    proof = folder / 'verified.json'
    config = folder / 'packaged-scale.json'
    if not config.is_file():
        config = folder / 'scale-proof-settings.json'
    if not config.is_file() or not proof.is_file():
        raise ValueError('Select a completed UCI scale proof folder.')
    parameters = json.loads(config.read_text(encoding='utf-8'))
    settings = parameters.get('settings', parameters)
    n = parameters['games']
    entrants = parameters.get('engine_count', 2)
    if not 2 <= entrants <= 1000 or not 6 <= n <= 100_000_000 or n % 6 or n % (entrants * (entrants - 1)):
        raise ValueError('Use whole paired cycles with a total divisible by six.')
    if settings.get('recording_mode', settings.get('recording')) != 'archive':
        raise ValueError('This verification requires full compact recording.')
    completed = json.loads(proof.read_text(encoding='utf-8'))
    if n != completed['games'] or completed.get('already', 0):
        raise ValueError('Select the original, uninterrupted proof.')
    dbfile = folder / 'arena.sqlite3'
    wal = folder / 'arena.sqlite3-wal'
    if (wal.exists() and wal.stat().st_size) or any(folder.glob('qa-connection-*.json')):
        raise ValueError('The proof must be closed and checkpointed.')
    if (folder / 'interrupted.pgn').stat().st_size:
        raise ValueError('An uninterrupted test must have an empty interruption journal.')
    tick = time.perf_counter()
    with ExitStack() as stack:
        db = stack.enter_context(closing(sqlite3.connect(dbfile.as_uri() + '?mode=ro&immutable=1', uri=True)))
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA cache_size=-32768')
        reuse_allowed = bool(settings.get('reuse_engines', settings.get('reuse')))
        checker = stack.enter_context(closing(Audit(db, folder, n, reuse_allowed, entrants)))
        journal = stack.enter_context((folder / 'games.pgn').open('rb', buffering=1024 * 1024))
        for idx, row in enumerate(db.execute(OFFICIAL), 1):
            try:
                checker.one(row, journal)
            except Exception as exc:
                raise ValueError(f'Game {row[0] + 1} failed independent verification.') from exc
            if idx % 50000 == 0:
                print(f'{idx:,} of {n:,} checked', file=sys.stderr, flush=True)
        result = checker.finish(journal)
        assert result['outcomes'] == completed['outcomes']
        assert result['pairs'] == completed['complete_pairs']
        assert journal.tell() == completed['pgn']
        return result | {'seconds': round(time.perf_counter() - tick, 3)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('workspace', type=Path)
    print(json.dumps(verify(parser.parse_args().workspace), indent=2))
