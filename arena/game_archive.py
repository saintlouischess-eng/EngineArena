"""Append-only, transaction-indexed files for finished attempts.

The SQLite database is the only commit authority. Payload bytes are fsynced
before their offsets become visible. A crash can leave an unreferenced tail,
never an index pointing at a not-yet-flushed record. A later writer allocates
a new file. Readers use only the prefix in their own committed snapshot.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid

from .record_codec import (BadRecord, MOVE_FIELDS, frames, inflate_zlib, log_frames,
                           log_rows, move_frames, move_rows, pgn_frames)

SEGMENT_SIZE = 64 * 1024 * 1024
MAX_WRITERS = 16
AUTO_GAMES = 10000
MAGIC = b'EA-PACK\x01'
MEMBER = b'GAME'
IDENTIFIER = re.compile(r'[0-9a-f]{32}')
FILE_NAME = re.compile(r'([0-9a-f]{32})-([0-9a-f]{32})(?:-([0-9a-f]{64}))?\.eag')
MODES = ('classic', 'archive', 'lean')


def register(db):
    # Called before the workspace-version insert. Older apps fail at that
    # insert, rather than treating sealed games as empty scoresheets.
    db.create_function('engine_arena_game_archive_v1', 0, lambda: 1, deterministic=True)


def enable_guard(db):
    db.execute('''CREATE TRIGGER IF NOT EXISTS requires_game_archive_v1
      BEFORE INSERT ON workspace_version
      BEGIN SELECT engine_arena_game_archive_v1(); END''')


def initialize(store):
    register(store.db)
    store.db.executescript("""
      CREATE TABLE IF NOT EXISTS game_archives(
        id TEXT PRIMARY KEY, tid TEXT NOT NULL, size INTEGER NOT NULL,
        digest BLOB NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        plies INTEGER NOT NULL DEFAULT 0, log_lines INTEGER NOT NULL DEFAULT 0,
        omitted INTEGER NOT NULL DEFAULT 0, last_log INTEGER NOT NULL DEFAULT 0,
        pgn_size INTEGER NOT NULL DEFAULT 0, moves_size INTEGER NOT NULL DEFAULT 0,
        logs_size INTEGER NOT NULL DEFAULT 0) WITHOUT ROWID;
      CREATE INDEX IF NOT EXISTS game_archives_tid ON game_archives(tid);
      CREATE TABLE IF NOT EXISTS game_records(
        aid TEXT PRIMARY KEY, archive TEXT NOT NULL REFERENCES game_archives(id),
        start INTEGER NOT NULL, after_pgn INTEGER NOT NULL,
        after_moves INTEGER NOT NULL, stop INTEGER NOT NULL,
        plies INTEGER NOT NULL, last_ply INTEGER NOT NULL, lines INTEGER NOT NULL,
        omitted INTEGER NOT NULL, CHECK(start<after_pgn AND after_pgn<=after_moves AND after_moves<=stop)
      ) WITHOUT ROWID;
      CREATE INDEX IF NOT EXISTS game_records_archive ON game_records(archive);
    """)
    store.archiver = Writer(store.path)


def supported(db):
    return bool(db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='game_records'").fetchone())


def file_header(tid, pack):
    return MAGIC + bytes.fromhex(tid) + bytes.fromhex(pack)


def attempt_header(aid):
    return MEMBER + hashlib.sha256(aid.encode('utf-8')).digest()[:16]


def archive_root(dbpath):
    path = Path(dbpath)
    if re.fullmatch(r'recovery-\d+\.sqlite3', path.name):
        return path.with_suffix('.records')
    return path.parent / 'records'


def path_for(dbpath, tid, identifier, digest):
    if not IDENTIFIER.fullmatch(tid) or not IDENTIFIER.fullmatch(identifier) or len(digest)!=32:
        raise BadRecord('Invalid game archive identity')
    dbpath = Path(dbpath)
    folder = archive_root(dbpath)
    suffix = '' if folder.name == 'records' else '-' + digest.hex()
    return folder / f'{tid}-{identifier}{suffix}.eag'


def db_file(db):
    return Path(db.execute('PRAGMA database_list').fetchone()[2])


def validate_folder(folder):
    if folder.is_symlink() or (hasattr(folder, 'is_junction') and folder.is_junction()):
        raise OSError('The game archive folder must not be a link or junction.')


@dataclass(frozen=True, slots=True)
class Record:
    aid: str
    path: Path
    start: int
    after_pgn: int
    after_moves: int
    stop: int
    plies: int
    last_ply: int
    lines: int
    omitted: int

    @contextmanager
    def stream(self):
        try:
            with self.path.open('rb') as f:
                f.seek(self.start)
                expected = attempt_header(self.aid)
                if f.read(len(expected)) != expected:
                    raise BadRecord('Attempt identity mismatch in the game archive')
                yield f
        except OSError as exc:
            raise BadRecord(f'Game history cannot be read from {self.path.name}. Check the records folder.') from exc

    def pgn(self):
        with self.stream() as f:
            start = self.start + len(attempt_header(self.aid))
            try:
                return b''.join(frames(f, start, self.after_pgn, b'P')).decode('utf-8')
            except UnicodeError as exc:
                raise BadRecord('Damaged PGN in game history') from exc

    def moves(self):
        received = 0
        with self.stream() as f:
            for row in move_rows(f, self.after_pgn, self.after_moves):
                received += 1
                yield row
        if received != self.plies:
            raise BadRecord('Archived move count failed verification')

    def logs(self, reverse=False):
        count = 0
        with self.stream() as f:
            for row in log_rows(f, self.after_moves, self.stop, reverse):
                count += 1
                yield row
        if count != self.lines:
            raise BadRecord('Archived diagnostic count failed verification')


def find(db, aid):
    try:
        row = db.execute('''SELECT a.tid,r.archive,a.digest,a.size,r.start,r.after_pgn,
            r.after_moves,r.stop,r.plies,r.last_ply,r.lines,r.omitted
            FROM game_records r JOIN game_archives a ON a.id=r.archive WHERE r.aid=?''',(aid,)).fetchone()
    except sqlite3.OperationalError as exc:
        if 'no such table: game_records' not in str(exc):
            raise
        return None
    if row is None:
        return None
    tid, ident, digest, size, *fields = row
    if fields[0] < len(MAGIC)+32 or fields[3] > size:
        raise BadRecord('Invalid archive index')
    return Record(aid, path_for(db_file(db),tid,ident,digest), *fields)


def all_moves(db, aid, record=None):
    """Move rows for reports and replay, from either representation."""
    if record is None:
        record = find(db, aid)
    if record is not None:
        for row in record.moves():
            yield dict(zip(MOVE_FIELDS, row), aid=aid)
    else:
        for row in db.execute('SELECT * FROM moves WHERE aid=? ORDER BY ply',(aid,)):
            yield dict(row)


def pgn_text(db, aid, pgn):
    if pgn is not None:
        return pgn
    record = find(db, aid)
    if record is None:
        raise BadRecord('Automatic PGN record missing from archive')
    return record.pgn()


def log_source(db, aid):
    """Reassemble legacy/plain and compressed diagnostics in original order."""
    import heapq

    def blocks():
        for row in db.execute('SELECT body FROM log_blocks WHERE aid=? ORDER BY id',(aid,)):
            try:
                values = json.loads(inflate_zlib(row[0]))
            except (ValueError, RecursionError) as exc:
                raise BadRecord('Invalid legacy log data') from exc
            yield from values
    plain = db.execute('SELECT id,line,created FROM logs WHERE aid=? ORDER BY id',(aid,))
    return heapq.merge(plain, blocks(), key=lambda row: row[0])


def move_source(db,aid):
    return db.execute('''SELECT ply,uci,san,fen,elapsed,clocks,info
                         FROM moves WHERE aid=? ORDER BY ply''',(aid,))


class Encoder:
    """One bounded streaming attempt. Lean is explicit and only for clean games."""
    def __init__(self, aid, pgn, moves, logs, lean=False):
        self.aid = aid
        self.pgn = pgn
        self.moves = moves
        self.logs = logs
        self.lean = lean
        self.plies = self.last_ply = self.lines = self.last_log = self.omitted = 0

    def _moves(self):
        for row in self.moves:
            self.plies += 1
            self.last_ply = row[0]
            yield row

    def _logs(self):
        for seq, line, stamp in self.logs:
            self.last_log = max(seq,self.last_log)
            if self.lean and (line.startswith(('> position ', '> go ')) or
                    (line.startswith('< info ') and not line.startswith('< info string '))):
                self.omitted += 1
                continue
            self.lines += 1
            yield seq,line,stamp

    def sections(self):
        yield pgn_frames(self.pgn)
        yield move_frames(self._moves())
        yield log_frames(self._logs())


class Writer:
    """Single writer. A failed transaction abandons the uncommitted file tail."""
    def __init__(self,path):
        self.path = Path(path)
        self.active = OrderedDict()

    def _new(self, tid):
        ident = uuid.uuid4().hex
        digest = hashlib.sha256()
        file = path_for(self.path, tid, ident, digest.digest())
        validate_folder(file.parent)
        file.parent.mkdir(exist_ok=True)
        header = file_header(tid,ident)
        with file.open('xb') as f:
            f.write(header)
        digest.update(header)
        return ident,file,len(header),digest

    def append(self, db, tid, attempt, *, flush=True):
        if not db.in_transaction:
            raise RuntimeError('Game archive writes must belong to a transaction')
        state = self.active.pop(tid, None)
        if state is not None:
            ident,file,start,old_hash = state
            saved = db.execute('SELECT size,digest FROM game_archives WHERE id=?',(ident,)).fetchone()
            if saved is None or saved[0] != start or saved[1] != old_hash.digest():
                state = None
            elif file.stat().st_size != start or file.is_symlink():
                raise BadRecord('Active game archive changed during play. Check the storage volume.')
        if state is None or state[2] >= SEGMENT_SIZE:
            enable_guard(db)
            state = self._new(tid)
        ident,file,start,old_hash = state
        digest = old_hash.copy()
        offsets = []
        with file.open('r+b',buffering=128*1024) as f:
            if f.seek(0,os.SEEK_END) != start:
                raise BadRecord('Unexpected game archive length')
            header = attempt_header(attempt.aid)
            f.write(header);digest.update(header)
            for frameset in attempt.sections():
                for frame in frameset:
                    f.write(frame);digest.update(frame)
                offsets.append(f.tell())
            f.flush()
            if flush:
                os.fsync(f.fileno())
        pg, mv, stop = offsets
        db.execute('''INSERT INTO game_archives
          (id,tid,size,digest,attempts,plies,log_lines,omitted,last_log,pgn_size,moves_size,logs_size)
          VALUES(?,?,?,?,1,?,?,?,?,?,?,?)
          ON CONFLICT(id) DO UPDATE SET size=excluded.size,digest=excluded.digest,
          attempts=attempts+1,plies=plies+excluded.plies,log_lines=log_lines+excluded.log_lines,
          omitted=omitted+excluded.omitted,last_log=max(last_log,excluded.last_log),
          pgn_size=pgn_size+excluded.pgn_size,moves_size=moves_size+excluded.moves_size,
          logs_size=logs_size+excluded.logs_size''',
          (ident,tid,stop,digest.digest(),attempt.plies,attempt.lines,attempt.omitted,attempt.last_log,
           pg-start,mv-pg,stop-mv))
        db.execute('''INSERT INTO game_records VALUES(?,?,?,?,?,?,?,?,?,?)''',
                   (attempt.aid,ident,start,pg,mv,stop,attempt.plies,attempt.last_ply,attempt.lines,attempt.omitted))
        self.active[tid] = (ident,file,stop,digest)
        if len(self.active)>MAX_WRITERS:
            self.active.popitem(last=False)
        return file


def seal(store, game, attempt, pgn, reason, result, policy, touched=None):
    from .models import FAILURES
    db, aid = store.db, attempt['id']
    lean = (policy == 'lean' and attempt['mode'] == 'original' and
            result != '*' and reason not in FAILURES and reason != 'manual_adjudication')
    record = Encoder(aid,pgn,move_source(db,aid),log_source(db,aid),lean)
    if touched is None:
        store.archiver.append(db,game['tid'],record)
    else:
        touched.add(store.archiver.append(db,game['tid'],record,flush=False))
    for table in ('moves','logs','log_blocks','log_packing','log_backlog'):
        db.execute(f'DELETE FROM {table} WHERE aid=?',(aid,))


def sync_files(touched):
    for file in touched:
        with file.open('r+b') as f:
            os.fsync(f.fileno())
