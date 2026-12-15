"""Recovery mirrors for completed-game files.

Each SQLite recovery point gets its own physical payload set. Published pack
filenames include the *committed prefix digest*, so copying the next version
of an active pack cannot break the previous snapshot. Publish files first,
then atomically replace the SQLite index. Only then collect retired files.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import uuid

from .game_archive import (FILE_NAME, IDENTIFIER, archive_root, file_header,
                           path_for, supported, validate_folder)
from .record_codec import BadRecord

CHUNK = 1024 * 1024
PROOF = 'verified-v1.json'
BACKUP_DIR = re.compile(r'recovery-[0-9]+\.records')


def manifest(db):
    if not supported(db):
        return []
    return list(db.execute('SELECT tid,id,digest,size FROM game_archives ORDER BY id'))


def signature(p):
    st=p.stat(follow_symlinks=False)
    if not stat.S_ISREG(st.st_mode) or getattr(st,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError('Unsafe link in the game archive')
    return [st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino]


def _bounded_read(fn,refs,workers=3):
    """File data only. No SQLite connection crosses a thread boundary.

    Independent hashes can use spare cores, including while Windows services
    another read. Do not enqueue thousands of futures or run an unbounded
    dirty-copy queue on a high-core-count machine.
    """
    width=min(workers,max(1,(os.cpu_count() or 1)//4))
    if len(refs)<8 or width==1:
        yield from map(fn,refs)
        return
    iterator=iter(refs)
    pending=deque()
    with ThreadPoolExecutor(max_workers=width,thread_name_prefix='ArchiveCheck') as pool:
        try:
            while True:
                while len(pending)<width*2:
                    ref=next(iterator,None)
                    if ref is None:break
                    pending.append(pool.submit(fn,ref))
                if not pending:break
                yield pending.popleft().result()
        finally:
            for future in pending:
                future.cancel()


def read_proof(directory):
    try:
        path = directory / PROOF
        if path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
            return {}
        saved = json.loads(path.read_text(encoding='utf-8'))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def write_proof(directory, hints):
    # Just a performance hint. A missing or invalid proof always costs a full
    # read. It never substitutes for the commit manifest in SQLite.
    tmp = directory / (uuid.uuid4().hex + '.proof.tmp')
    try:
        with tmp.open('x', encoding='utf-8') as fp:
            json.dump(hints,fp,separators=(',',':'))
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp,directory/PROOF)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _prefix(src, ref, target=None):
    tid, ident, expected, remaining = ref
    if src.is_symlink() or remaining < 40:
        raise BadRecord('Invalid archive source')
    mac = hashlib.sha256()
    with src.open('rb') as f:
        first = True
        while remaining:
            data = f.read(min(CHUNK,remaining))
            if not data:
                raise BadRecord(f'Incomplete game archive {src.name}')
            if first and not data.startswith(file_header(tid,ident)):
                raise BadRecord(f'Incorrect archive identity for {src.name}')
            first = False
            mac.update(data)
            if target is not None:
                target.write(data)
            remaining -= len(data)
    if mac.digest() != expected:
        raise BadRecord(f'Game archive checksum failed for {src.name}')


def copy_checked(src, dest, ref, *, keep_damaged=False):
    """Publish one bounded prefix after verifying both source and disk output."""
    validate_folder(dest.parent)
    dest.parent.mkdir(exist_ok=True)
    tmp=dest.parent/(uuid.uuid4().hex+'.archive.tmp')
    try:
        with tmp.open('xb') as f:
            _prefix(src,ref,f)
            f.flush()
            os.fsync(f.fileno())
        _prefix(tmp,ref)
        if keep_damaged and dest.exists():
            if dest.is_symlink():
                raise OSError('Cannot replace a link in the game archive')
            # Keep the original for diagnosis even on an interrupted repair.
            damaged=dest.with_name(dest.name+'.damaged-'+uuid.uuid4().hex)
            shutil.copy2(dest,damaged)
        os.replace(tmp,dest)
    finally:
        tmp.unlink(missing_ok=True)


def inspect(p, ref, hints, *, force=False, exact=False):
    try:
        mark=signature(p)
        if mark[0]<ref[3] or (exact and mark[0]!=ref[3]):
            return None
        receipt=[ref[2].hex(),ref[3],*mark]
        if force or hints.get(p.name)!=receipt:
            _prefix(p,ref)
        return receipt
    except (OSError, BadRecord):
        return None


def check_set(db, dbpath, *, force=False, repair_from=None, cancel=None, progress=None):
    """Return number of repairs. Never silently downgrade to an older game."""
    refs=manifest(db)
    if not refs:
        return 0
    folder=archive_root(dbpath)
    validate_folder(folder)
    hints={} if force else read_proof(folder)
    new={}
    repairs=0
    def verify_one(ref):
        if cancel and cancel():
            raise InterruptedError('Verification stopped by request')
        tid,ident,digest,size=ref
        file=path_for(dbpath,tid,ident,digest)
        mark=inspect(file,ref,hints,force=force)
        repaired=0
        if not mark and repair_from is not None:
            # Even a longer copy may contain the right prefix. Trust a match
            # only after hashing those exact bytes against this SQLite index.
            for directory in repair_from:
                validate_folder(directory)
                for candidate in directory.glob(f'{tid}-{ident}-*.eag'):
                    if not FILE_NAME.fullmatch(candidate.name):
                        continue
                    if not inspect(candidate,ref,{},force=True):
                        continue
                    copy_checked(candidate,file,ref,keep_damaged=True)
                    mark=[digest.hex(),size,*signature(file)]
                    repaired=1
                    break
                if mark:
                    break
        if not mark:
            raise BadRecord(f'Missing or damaged game history: {file.name}. Keep the entire workspace together, including records and backups. No results were reset.')
        return file.name,mark,repaired
    for i,(name,mark,repaired) in enumerate(_bounded_read(verify_one,refs,4),1):
        repairs+=repaired
        new[name]=mark
        if progress and (i%8==0 or i==len(refs)):
            progress(i,len(refs))
    if new!=hints and repair_from is not None:
        write_proof(folder,new)
    return repairs


def backup_dirs(folder):
    parent=folder/'backups'
    if not parent.is_dir():
        return []
    validate_folder(parent)
    return [p for p in parent.iterdir() if BACKUP_DIR.fullmatch(p.name) and p.is_dir() and not p.is_symlink() and not (hasattr(p,'is_junction') and p.is_junction())]


def verify_open(store, checked, progress=None):
    if not store.db.execute('SELECT 1 FROM game_archives LIMIT 1').fetchone():
        return
    repaired=check_set(store.db,store.path,force=checked,repair_from=backup_dirs(store.folder),progress=progress)
    if repaired:
        store.warning=(store.warning+f' Repaired {repaired} game archive files from verified recovery copies.').strip()


def prepare_restore(db, snapshot, dest, progress=None):
    """Restore checked external data before installing a recovered main DB."""
    refs=manifest(db)
    check_set(db,snapshot,force=True,
              progress=(lambda done,count:progress(done,2*count)) if progress else None)
    def restore_one(ref):
        tid,ident,digest,size=ref
        original=path_for(snapshot,tid,ident,digest)
        target=path_for(dest,tid,ident,digest)
        validate_folder(target.parent)
        if not inspect(target,ref,{},force=True):
            copy_checked(original,target,ref,keep_damaged=True)
    for i,_ in enumerate(_bounded_read(restore_one,refs,2),1):
        if progress and (not i%8 or i==len(refs)):progress(len(refs)+i,2*len(refs))


def backup_records(store, db, target):
    refs=manifest(db)
    directory=archive_root(target)
    hints={}
    copied=retained=0
    expected={}
    if refs:
        validate_folder(directory)
        validate_folder(archive_root(store.path))
        hints=read_proof(directory)
        store._backup_progress(phase='copying history',percent=0,archive_files=len(refs))
    primary=archive_root(store.path)
    source_proof=read_proof(primary) if refs else {}
    changed=False
    def make_copy(ref):
        if getattr(store,'backup_cancel',None) and store.backup_cancel():
            raise InterruptedError('Conversion paused while verifying the copy')
        tid,ident,digest,size=ref
        source=path_for(store.path,tid,ident,digest)
        dest=path_for(target,tid,ident,digest)
        mark=inspect(dest,ref,hints,exact=True)
        if mark:return dest.name,mark,size,0,None
        before=signature(source)
        copy_checked(source,dest,ref)
        after=signature(source)
        # The primary may be growing concurrently. Only immutable versions,
        # read and hashed without a change, are eligible for the clean-open hint.
        source_mark=(source.name,[digest.hex(),size,*after]) if before==after and after[0]==size else None
        return dest.name,[digest.hex(),size,*signature(dest)],0,size,source_mark
    for i,(name,mark,reused,written,origin) in enumerate(_bounded_read(make_copy,refs,2),1):
        expected[name]=mark
        retained+=reused
        copied+=written
        if origin:
            key,value=origin
            changed|=source_proof.get(key)!=value
            source_proof[key]=value
        if i%8==0 or i==len(refs):
            store._backup_progress(phase='copying history',percent=round(100*i/len(refs),1))
    if changed:write_proof(primary,source_proof)
    return expected,copied,retained


def _is_owned(path, match):
    if not match or path.is_symlink() or not path.is_file():
        return False
    with path.open('rb') as fp:
        return fp.read(40)==file_header(match[1],match[2])


def published(target,expected):
    """Only after durable publication. Other generations remain independent."""
    directory=archive_root(target)
    if not directory.exists():
        return
    validate_folder(directory)
    for path in directory.iterdir():
        if path.name in expected:
            continue
        m=FILE_NAME.fullmatch(path.name)
        if m and m[3] and _is_owned(path,m):
            path.unlink(missing_ok=True)
    if expected:
        write_proof(directory,expected)
    else:
        (directory/PROOF).unlink(missing_ok=True)
        try:
            directory.rmdir()
        except OSError:
            pass


def forget_deleted(store,tids):
    # The recovery ledger has already been applied to every SQLite index.
    # Only remove files owned by this format and an explicitly deleted ID.
    removed={tid for tid in tids if isinstance(tid,str) and IDENTIFIER.fullmatch(tid)}
    if not removed:
        return
    for tid in removed:
        store.archiver.active.pop(tid,None)
    for directory in [archive_root(store.path), *backup_dirs(store.folder)]:
        if not directory.exists():
            continue
        validate_folder(directory)
        for path in directory.iterdir():
            m=FILE_NAME.fullmatch(path.name)
            if m and m[1] in removed and _is_owned(path,m):
                path.unlink(missing_ok=True)


def files_size(folder):
    if not folder.is_dir():
        return 0
    validate_folder(folder)
    total=0
    # Only the live disk-usage display may race a recovery pool rotation.
    # A disappearing entry cannot be counted. Never suppress other IO errors
    # and never use this best-effort figure as evidence of backup integrity.
    try:
        with os.scandir(folder) as entries:
            for f in entries:
                if FILE_NAME.fullmatch(f.name) and f.is_file(follow_symlinks=False):
                    try:total+=f.stat(follow_symlinks=False).st_size
                    except FileNotFoundError:pass
    except FileNotFoundError:return 0
    return total


def snapshot_size(path):
    from .session_backup import size
    try:return path.stat().st_size+files_size(archive_root(path))+size(path)
    except FileNotFoundError:return 0


def current_backup_valid(path):
    """An unchanged SQLite header alone is insufficient for a multi-file backup."""
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            check_set(db,path)
        return True
    except (sqlite3.Error,OSError):
        return False
