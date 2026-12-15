"""Content-addressed roster snapshots for expanding round robins.

Revisions preserve the exact frozen attempt IDs, never the current official
pointers. An expanding event often archives the same six-figure game list
dozens of times. Number-aligned pages allow unchanged areas to be shared even
if a participant is withdrawn and their old results leave later standings.
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
import zlib

from .game_archive import enable_guard
from .record_codec import BadRecord, inflate_zlib

PAGE=512
TEXT_CHUNK=1024*1024
TAG='_frozen_roster_v1'
FIXED=struct.Struct('<Q16s16s')
HEX=re.compile('[a-f0-9]{32}')


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS rr_payloads(
          tid TEXT,hash BLOB,body BLOB NOT NULL,PRIMARY KEY(tid,hash)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS rr_pages(
          tid TEXT,revision INTEGER,kind TEXT,page INTEGER,n INTEGER NOT NULL,hash BLOB NOT NULL,
          PRIMARY KEY(tid,revision,kind,page),
          FOREIGN KEY(tid,hash) REFERENCES rr_payloads(tid,hash)) WITHOUT ROWID;
    ''')


def _encode_group(rows):
    if all(HEX.fullmatch(gid) and HEX.fullmatch(aid) and n>=0 for n,gid,aid in rows):
        return b'F'+b''.join(FIXED.pack(n,bytes.fromhex(gid),bytes.fromhex(aid)) for n,gid,aid in rows)
    return b'J'+json.dumps(rows,separators=(',',':')).encode()


def _group(data):
    if data[:1]==b'F':
        if (len(data)-1)%FIXED.size:
            raise BadRecord('Invalid roster game page size')
        yield from ((number,gid.hex(),aid.hex()) for number,gid,aid in FIXED.iter_unpack(data[1:]))
    elif data[:1]==b'J':
        yield from (tuple(row) for row in json.loads(data[1:]))
    else:
        raise BadRecord('Invalid game page encoding')


def _aligned(rows):
    group=[]
    block=previous=-1
    for number,gid,aid in rows:
        if not isinstance(number,int) or number<=previous:
            raise BadRecord('Missing, repeated or unordered game in a roster revision')
        index=number//PAGE
        if index!=block and group:
            yield block,group
            group=[]
        previous=number
        block=index
        group.append((number,gid,aid))
    if group:
        yield block,group


def _include(manifest,page,n,digest):
    manifest.update(struct.pack('<QQ',page,n)+digest)


def write(db,tid,revision,created,raw,rows):
    """Must run in the same transaction as the actual roster change."""
    if not db.in_transaction:
        raise RuntimeError('A roster archive requires a transaction')
    enable_guard(db)
    data=raw.encode('utf8')
    old=json.loads(raw)
    index={'games':0,'size':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    def page(kind,no,n,value):
        digest=hashlib.sha256(value).digest()
        # Previous revisions usually own this exact page already.
        if not db.execute('SELECT 1 FROM rr_payloads WHERE tid=? AND hash=?',(tid,digest)).fetchone():
            db.execute('INSERT INTO rr_payloads VALUES(?,?,?)',(tid,digest,zlib.compress(value,3)))
        db.execute('INSERT INTO rr_pages VALUES(?,?,?,?,?,?)',(tid,revision,kind,no,n,digest))
        return digest
    for i,pos in enumerate(range(0,len(data),TEXT_CHUNK)):
        chunk=data[pos:pos+TEXT_CHUNK]
        page('T',i,len(chunk),chunk)
    manifest=hashlib.sha256()
    for number,block in _aligned(rows):
        digest=page('G',number,len(block),_encode_group(block))
        _include(manifest,number,len(block),digest)
        index['games']+=len(block)
    index['manifest']=manifest.hexdigest()
    # These are the only paths used by the history picker and legacy admission
    # policy reconstruction. The full setup is always available on demand.
    summary={'name':old['name'],'total':old['total'],'settings':{
             'rr_admission':old.get('settings',{}).get('rr_admission')},TAG:index}
    db.execute('INSERT INTO rr_revisions VALUES(?,?,?,?)',
               (tid,revision,created,json.dumps(summary,separators=(',',':'))))
    return index['games']


def _pages(db,tid,revision,kind,schema):
    if schema not in ('main','old'):
        raise ValueError('Unknown roster snapshot source')
    query=f'''SELECT p.page,p.n,p.hash,b.body FROM {schema}.rr_pages p
        JOIN {schema}.rr_payloads b ON b.tid=p.tid AND b.hash=p.hash
        WHERE p.tid=? AND p.revision=? AND p.kind=? ORDER BY p.page'''
    for page,n,digest,compressed in db.execute(query,(tid,revision,kind)):
        data=inflate_zlib(compressed,4*TEXT_CHUNK)
        if hashlib.sha256(data).digest()!=digest:
            raise BadRecord('Roster history checksum mismatch')
        yield page,n,digest,data


def full_text(db,tid,revision,raw,schema='main'):
    if TAG not in raw:
        return raw
    spec=json.loads(raw).get(TAG)
    if not spec:
        return raw
    body=bytearray()
    for page,n,_,data in _pages(db,tid,revision,'T',schema):
        if page*TEXT_CHUNK!=len(body) or len(data)!=n or len(body)+n>spec['size']:
            raise BadRecord('Missing or out-of-order roster history')
        body.extend(data)
    if len(body)!=spec['size'] or hashlib.sha256(body).hexdigest()!=spec['sha256']:
        raise BadRecord('Roster history is incomplete')
    return body.decode('utf8')


def game_rows(db,tid,revision,raw,schema='main'):
    if schema not in ('main','old'):
        raise ValueError('Unknown roster snapshot source')
    meta=json.loads(raw).get(TAG) if TAG in raw else None
    if meta is None:
        # Standard older workspaces keep one (game,attempt) pair per row.
        query=f'''SELECT g.number,r.gid,r.aid FROM {schema}.rr_revision_games r
              LEFT JOIN {schema}.games g ON g.id=r.gid AND g.tid=r.tid
              WHERE r.tid=? AND r.revision=? ORDER BY g.number'''
        yield from db.execute(query,(tid,revision))
        return
    count=0
    manifest=hashlib.sha256()
    previous=-1
    for page,n,digest,data in _pages(db,tid,revision,'G',schema):
        _include(manifest,page,n,digest)
        actual=0
        for number,gid,aid in _group(data):
            if number<=previous or number//PAGE!=page:
                raise BadRecord('Invalid game order in saved roster')
            previous=number
            actual+=1
            yield number,gid,aid
        if actual!=n:
            raise BadRecord('Incomplete game page in saved roster')
        count+=n
    if count!=meta['games'] or manifest.hexdigest()!=meta['manifest']:
        raise BadRecord('Roster game manifest does not match its contents')


def copy_all(db):
    for tid,revision,created,raw in db.execute('SELECT * FROM old.rr_revisions ORDER BY tid,revision'):
        write(db,tid,revision,created,full_text(db,tid,revision,raw,'old'),
              game_rows(db,tid,revision,raw,'old'))


def count(db):
    n=db.execute('SELECT count(*) FROM rr_revision_games').fetchone()[0]
    if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='rr_pages'").fetchone():
        n+=db.execute("SELECT coalesce(sum(n),0) FROM rr_pages WHERE kind='G'").fetchone()[0]
    return n


def verify(db):
    """One revision at a time, without hydrating the entire tournament."""
    counts=0
    for tid,rev,raw in db.execute('SELECT tid,revision,body FROM rr_revisions ORDER BY tid,revision'):
        if TAG not in raw:
            continue
        full_text(db,tid,rev,raw)
        counts+=sum(1 for _ in game_rows(db,tid,rev,raw))
    return counts
