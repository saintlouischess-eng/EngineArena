"""Small, independent recovery updates for activity and display-only changes.

A full snapshot remains immutable. A recovery update can only replace the
two observation tables and the 'ui' and 'tournament_draft' preference keys.
Engine registrations, game evidence, clocks, scheduling and ratings NEVER
use this path. Every other change requires a verified full snapshot.

One atomic companion per slot, tied to a random 128-bit ID inside the
already-verified SQLite image. A failed rotation cannot attach a previous
slot's activity or preferences to a later generation. Older backups work
without companions. Treat the database plus records as the primary evidence
even when a damaged session file cannot be read.
"""
from __future__ import annotations

from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid
import zlib

from .record_codec import BadRecord

MAGIC=b'EA-SESSION\x01'
# Over the limit, fall back to the ordinary full backup. A malformed
# companion must never be able to force unbounded decompression or parsing.
MAX_RAW=32*1024*1024
MAX_LINE=4*1024*1024
PREFERENCES=('ui','tournament_draft')
READS=(
    'SELECT id,started,last_seen,ended,outcome FROM activity_sessions ORDER BY id',
    'SELECT session,tid,state,started,last_seen FROM activity_spans ORDER BY session,tid,started',
    "SELECT name,body FROM preferences WHERE name IN ('ui','tournament_draft') ORDER BY name"
)
WRITES=(
    'INSERT INTO activity_sessions(id,started,last_seen,ended,outcome) VALUES(?,?,?,?,?)',
    'INSERT INTO activity_spans(session,tid,state,started,last_seen) VALUES(?,?,?,?,?)',
    'INSERT INTO preferences(name,body) VALUES(?,?)'
)


class TooLarge(Exception):
    pass


def install_stamp(db):
    # This row belongs to the private destination, never the tournament DB.
    key=uuid.uuid4().hex
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS recovery_stamp_v1(
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),generation TEXT NOT NULL)""")
        db.execute('INSERT OR REPLACE INTO recovery_stamp_v1 VALUES(1,?)',(key,))
    return key


def stamp(db):
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='recovery_stamp_v1' AND type='table'").fetchone():
        return None
    row=db.execute('SELECT generation FROM recovery_stamp_v1 WHERE singleton=1').fetchone()
    return row[0] if row and isinstance(row[0],str) and re.fullmatch('[0-9a-f]{32}',row[0]) else None


def side(path):
    return Path(path).with_suffix('.session')


def size(path):
    try:return side(path).stat().st_size
    except FileNotFoundError:return 0


def discard(path):
    # Only remove the file produced by this protocol.
    p=side(path)
    if p.is_symlink() or not p.is_file():return
    with p.open('rb') as f:
        if f.read(len(MAGIC))!=MAGIC:return
    p.unlink(missing_ok=True)


def _write(db,temporary,key):
    digest=hashlib.sha256()
    total=0
    with temporary.open('xb') as f:
        f.write(MAGIC+bytes.fromhex(key)+bytes(32))
        with gzip.GzipFile(filename='',mode='wb',compresslevel=1,fileobj=f,mtime=0) as out:
            for group,sql in enumerate(READS):
                for row in db.execute(sql):
                    raw=(json.dumps([group,*row],ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode()
                    total+=len(raw)
                    if total>MAX_RAW or len(raw)>MAX_LINE:raise TooLarge()
                    digest.update(raw)
                    out.write(raw)
        f.seek(len(MAGIC)+16)
        f.write(digest.digest())
        f.flush()
        os.fsync(f.fileno())
    return digest.hexdigest()


def _read(p,key,dest=None):
    if p.is_symlink():raise BadRecord('Linked activity recovery file')
    digest=hashlib.sha256()
    total=0
    try:
        with p.open('rb') as f:
            if f.read(len(MAGIC))!=MAGIC:raise BadRecord('Unknown activity recovery format')
            saved=f.read(16)
            if len(saved)!=16:raise BadRecord('Incomplete activity recovery header')
            if saved.hex()!=key:return None  # A retired generation, following an interrupted rotation.
            recorded=f.read(32)
            with gzip.GzipFile(mode='rb',fileobj=f) as inp:
                while raw:=inp.readline(MAX_LINE+1):
                    total+=len(raw)
                    if len(raw)>MAX_LINE or total>MAX_RAW:raise BadRecord('Oversized activity recovery record')
                    digest.update(raw)
                    values=json.loads(raw)
                    if not isinstance(values,list) or not values:raise BadRecord('Invalid activity recovery row')
                    kind=values[0]
                    if type(kind) is not int or kind not in (0,1,2) or len(values)!=(3 if kind==2 else 6):
                        raise BadRecord('Invalid activity recovery fields')
                    if kind==2 and values[1] not in PREFERENCES:
                        raise BadRecord('Unexpected preference key in activity recovery file')
                    if dest is not None:dest.execute(WRITES[kind],values[1:])
        if digest.digest()!=recorded:raise BadRecord('Activity recovery checksum failed')
        return digest.hexdigest()
    except (OSError,EOFError,ValueError,RecursionError,TypeError,zlib.error) as error:
        raise BadRecord('Unreadable activity recovery file') from error


def verify(path,db):
    key=stamp(db)
    if not key or not side(path).exists():return None
    return _read(side(path),key)


def current(path,expected):
    if not expected:return True
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
            return verify(path,db)==expected
    except (OSError,sqlite3.Error):return False


def publish(path,source):
    """Only after validating the existing SQLite and game history signatures."""
    output=side(path)
    if output.is_symlink():raise OSError('The activity recovery path must not be a link')
    if output.exists():
        with output.open('rb') as f:
            if f.read(len(MAGIC))!=MAGIC:
                return None  # Do not overwrite another application's file.
    temporary=output.with_name(output.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as dest:
            key=stamp(dest)
            if not key:return None
            version=dest.execute('SELECT identity,revision FROM workspace_version WHERE singleton=1').fetchone()
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=10)) as db:
            db.execute('BEGIN')
            if db.execute('SELECT identity,revision FROM workspace_version WHERE singleton=1').fetchone()!=version:
                return None
            digest=_write(db,temporary,key)
        if _read(temporary,key)!=digest:raise BadRecord('Could not verify activity recovery data')
        os.replace(temporary,output)
        return dict(session_sha256=digest,session_bytes=output.stat().st_size)
    except (TooLarge,TypeError,ValueError):
        return None
    finally:
        temporary.unlink(missing_ok=True)


def merge(db,candidate):
    """Apply only on a private restore or cleanup image, inside one transaction."""
    p=side(candidate)
    if not p.exists():return ''
    key=stamp(db)
    if not key:return ''
    try:
        expected=_read(p,key)
        if not expected:return ''
        with db:
            db.execute('DELETE FROM activity_spans')
            db.execute('DELETE FROM activity_sessions')
            db.execute("DELETE FROM preferences WHERE name IN ('ui','tournament_draft')")
            if _read(p,key,db)!=expected:raise BadRecord('Activity file changed during recovery')
            for name in ('activity_spans','activity_sessions','preferences'):
                if db.execute(f'PRAGMA integrity_check({name})').fetchone()[0]!='ok':
                    raise BadRecord('The recovered activity tables did not pass verification')
        return ' Activity and display settings restored.'
    except (sqlite3.Error,OSError):
        # The last fully verified database remains usable. No part of an
        # unreadable update can be applied. Preserve the companion for diagnosis.
        return ' Recent activity and display settings could not be restored. The verified game backup was used.'


def restore(candidate,replacement):
    if not side(candidate).is_file():return ''
    with closing(sqlite3.connect(replacement)) as db:
        db.execute('PRAGMA journal_mode=DELETE')
        db.execute('PRAGMA synchronous=FULL')
        return merge(db,candidate)
