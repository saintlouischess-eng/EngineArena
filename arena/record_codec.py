"""Versioned frames for Engine Arena's completed-game records.

No pickles or implicit object construction. Every compressed frame has a type,
a bounded decoded size, a checksum, and a reverse length. A reader can jump
to a single attempt or read the last diagnostics without inflating other games.
A second, SHA-256 digest covers the entire committed file prefix for recovery.
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator
import json
import sqlite3
import struct
import threading
from typing import BinaryIO
import zlib

from . import transcript

try:
    import zstandard as zstd
except ImportError:  # The source distribution also supports a zlib-only writer.
    zstd = None

# Little endian throughout. Bytes 0..1 identify format and version, 2 the
# section (P, M or L), and 3 the codec. Sizes do not include the framing.
HEADER = struct.Struct('<2sccIII')
TRAILER = struct.Struct('<I')
VERSION = b'A1'
MAX_RAW = 32 * 1024 * 1024
MAX_STORED = MAX_RAW + 1024 * 1024
MOVE_FIELDS = ('ply', 'uci', 'san', 'fen', 'elapsed', 'clocks', 'info')
_context = threading.local()


class BadRecord(sqlite3.DatabaseError):
    """Treat missing or invalid history as a saving/integrity failure."""


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def _frame(tag: bytes, data: bytes) -> bytes:
    if not 0 < len(data) <= MAX_RAW:
        raise BadRecord('Game archive block is outside the supported size range')
    if zstd is not None:
        # Contexts are not thread safe. Share per thread, not per game and not
        # across the reader workers. Keep the larger level for verbose transcripts.
        level = 6 if tag == b'L' else 3
        contexts = getattr(_context, 'encoders', None)
        if contexts is None:
            contexts = _context.encoders = {}
        if level not in contexts:
            contexts[level] = zstd.ZstdCompressor(level=level, write_content_size=True)
        stored = contexts[level].compress(data)
        codec = b'S'
    else:
        stored = zlib.compress(data, 5)
        codec = b'Z'
    prefix = HEADER.pack(VERSION, tag, codec, len(stored), len(data), zlib.crc32(data))
    return prefix + stored + TRAILER.pack(len(prefix) + len(stored) + TRAILER.size)


def _pread(f: BinaryIO, size: int) -> bytes:
    data = f.read(size)
    if len(data) != size:
        raise BadRecord('Truncated game history. Check the workspace and its recovery copies.')
    return data


def inflate_zlib(data: bytes, limit: int = MAX_RAW) -> bytes:
    """Bounded decoder for both legacy diagnostics and fallback frames."""
    try:
        dec = zlib.decompressobj()
        raw = dec.decompress(data, limit + 1)
    except zlib.error as exc:
        raise BadRecord('Invalid compressed game data') from exc
    if not dec.eof or dec.unused_data or len(raw) > limit:
        raise BadRecord('Truncated or oversized game data')
    return raw


def _inflate(codec: bytes, payload: bytes, length: int) -> bytes:
    if codec == b'Z':
        return inflate_zlib(payload, length)
    if codec != b'S':
        raise BadRecord('Unsupported game history codec')
    if zstd is None:
        raise BadRecord('This workspace requires the Zstandard decoder included in Engine Arena.')
    try:
        if zstd.frame_content_size(payload) != length:
            raise BadRecord('Compressed game length does not match its index')
        if not hasattr(_context, 'decoder'):
            _context.decoder = zstd.ZstdDecompressor(max_window_size=MAX_RAW)
        return _context.decoder.decompress(payload, max_output_size=length, allow_extra_data=False)
    except zstd.ZstdError as exc:
        raise BadRecord('Invalid Zstandard game history') from exc


def frames(f: BinaryIO, begin: int, end: int, tag: bytes, reverse=False) -> Iterator[bytes]:
    minimum = HEADER.size + TRAILER.size + 1
    if not 0 <= begin <= end:
        raise BadRecord('Invalid game record offset')
    while begin < end:
        if end - begin < minimum:
            raise BadRecord('Truncated game record header')
        if reverse:
            f.seek(end - TRAILER.size)
            size = TRAILER.unpack(_pread(f, TRAILER.size))[0]
            if not minimum <= size <= end - begin:
                raise BadRecord('Invalid reverse game offset')
            start = end - size
        else:
            start = begin
        f.seek(start)
        version, kind, codec, n, length, crc = HEADER.unpack(_pread(f, HEADER.size))
        if (version, kind) != (VERSION, tag) or not 0 < length <= MAX_RAW or not 0 < n <= MAX_STORED:
            raise BadRecord('Invalid game record header')
        stop = start + HEADER.size + n + TRAILER.size
        if stop > end or (reverse and stop != end):
            raise BadRecord('Invalid game record extent')
        packed = _pread(f, n)
        if TRAILER.unpack(_pread(f, TRAILER.size))[0] != stop - start:
            raise BadRecord('Game record boundary mismatch')
        data = _inflate(codec, packed, length)
        if len(data) != length or zlib.crc32(data) != crc:
            raise BadRecord('Game history checksum failed')
        yield data
        if reverse:
            end = start
        else:
            begin = stop


def pgn_frames(pgn: str) -> Iterator[bytes]:
    raw = pgn.encode('utf-8')
    for at in range(0, len(raw), 2**20):
        yield _frame(b'P', raw[at:at+2**20])


def move_frames(rows: Iterable) -> Iterator[bytes]:
    # Column order reduces repeated JSON keys and keeps identical controls and
    # FEN fragments together. Preserve raw clock/telemetry strings and binary64
    # elapsed values (JSON's shortest round-trip decimal), including unknown keys.
    chunk = []
    approx = 0
    for row in rows:
        chunk.append(tuple(row))
        approx += sum(len(x) for x in row if isinstance(x, str))
        if len(chunk) >= 256 or approx >= 512 * 1024:
            yield _frame(b'M', _json(list(zip(*chunk))))
            chunk.clear()
            approx = 0
    if chunk:
        yield _frame(b'M', _json(list(zip(*chunk))))


def move_rows(f, begin, end):
    for raw in frames(f, begin, end, b'M'):
        try:
            columns = json.loads(raw)
            if len(columns) != len(MOVE_FIELDS) or not 0 < len(columns[0]) <= 256:
                raise ValueError
            yield from zip(*columns, strict=True)
        except (TypeError, ValueError, IndexError, KeyError, RecursionError) as exc:
            raise BadRecord('Malformed move record') from exc


def log_frames(rows: Iterable) -> Iterator[bytes]:
    # Each flush usually has the same timestamp and consecutive identifiers.
    # Store those values once per run. Gaps from other games start a new run.
    runs = []
    n = size = 0
    for key, line, stamp in rows:
        if not runs or runs[-1][1] != stamp or runs[-1][0] + len(runs[-1][2]) != key:
            runs.append([key, stamp, []])
        runs[-1][2].append(line)
        n += 1
        size += len(line) + 12
        if size >= 1280 * 1024 or n >= transcript.MAX_LINES:
            yield _frame(b'L', transcript.pack(runs,n) or _json(runs))
            runs = []
            n = size = 0
    if runs:
        yield _frame(b'L', transcript.pack(runs,n) or _json(runs))


def log_rows(f, begin, end, reverse=False):
    for raw in frames(f, begin, end, b'L', reverse):
        try:
            groups = transcript.unpack(raw) if raw.startswith(transcript.MAGIC) else json.loads(raw)
            for seq, stamp, lines in reversed(groups) if reverse else groups:
                if not isinstance(seq, int) or not isinstance(lines, list):
                    raise ValueError
                for n in range(len(lines)-1, -1, -1) if reverse else range(len(lines)):
                    yield seq+n, lines[n], stamp
        except (TypeError, ValueError, IndexError, KeyError, RecursionError) as exc:
            raise BadRecord('Malformed diagnostic record') from exc
