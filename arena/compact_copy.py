"""Build a separate, resumable large-tournament workspace.

A conversion copies from a paused database. It never rewrites or vacuums the
source. Workers can transcode different attempts, but a single writer publishes
them in original outbox order. Every checkpoint includes the two PGN offsets.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing, contextmanager, ExitStack
from dataclasses import dataclass
import itertools
import json
import multiprocessing
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time

from . import game_archive as archive
from .opening_catalog import expand, serialize, PAGE
from .record_codec import BadRecord
from .store import Store, SavingError, encode

MARKER = '.copy-in-progress.json'
BATCH_GAMES = 64
MAX_JOB_BYTES = 4 << 20
STREAMS = ('games', 'interrupted')
_task_db = None


def connect(path):
    db=sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=10)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    db.execute('PRAGMA cache_size=-16384')
    db.execute('BEGIN')
    return db


def _worker_open(path, identity):
    global _task_db
    import psutil
    if os.name=='nt':
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    _task_db=connect(path)
    if workspace(_task_db)!=identity:
        raise ValueError('The original workspace changed before copying could start.')


def _cancelled(cancel):
    if cancel and cancel():
        raise InterruptedError('Conversion stopped. The original workspace is unchanged.')


def workspace(db):
    return tuple(db.execute('SELECT identity,revision FROM workspace_version WHERE singleton=1').fetchone())


def _records(db, aid, pgn, old, fen):
    first_white=fen.split()[1]=='w'
    if old:
        record=archive.find(db,aid)
        if record is not None:
            # A late engine diagnostic can have been saved after the game.
            import heapq
            logs=heapq.merge(record.logs(),archive.log_source(db,aid),key=lambda row:row[0])
            encoder=archive.Encoder(aid,record.pgn(),record.moves(),logs,first_white=first_white)
            encoder.omitted=record.omitted
            return encoder
    if pgn is None:
        raise BadRecord('Missing source PGN')
    return archive.Encoder(aid,pgn,archive.move_source(db,aid),archive.log_source(db,aid),first_white=first_white)


@dataclass
class Encoded:
    aid: str
    plies: int
    last_ply: int
    lines: int
    last_log: int
    omitted: int
    blocks: tuple

    def sections(self):
        return self.blocks


def _encode_one(db, aid, pgn, old, fen):
    encoder=_records(db,aid,pgn,old,fen)
    blocks=[]
    size=0
    for section in encoder.sections():
        group=[]
        for frame in section:
            group.append(frame)
            size+=len(frame)
            if size>MAX_JOB_BYTES:
                # Fall back to the bounded streaming reader on the writer.
                return None
        blocks.append(group)
    return Encoded(aid,encoder.plies,encoder.last_ply,encoder.lines,encoder.last_log,
                   encoder.omitted,tuple(blocks))


def _job(keys):
    db=_task_db
    return [_encode_one(db,aid,pgn,pgn is None,fen) for aid,pgn,fen in keys]


def _ordered(db,path,workers,after,identity):
    cursor=db.execute('''SELECT o.id,o.aid,o.stream,o.pgn,g.tid,json_extract(g.opening,'$.fen') fen FROM outbox o
                         JOIN attempts a ON a.id=o.aid JOIN games g ON g.id=a.gid
                         WHERE o.id>? ORDER BY o.id''',(after,))
    if workers<=1:
        for row in cursor:
            yield row,_records(db,row['aid'],row['pgn'],row['pgn'] is None,row['fen'])
        return
    # A small submission window bounds outstanding compressed results. Do not
    # use Executor.map here: on Python 3.12 it eagerly consumes the whole query.
    with ProcessPoolExecutor(max_workers=workers,mp_context=multiprocessing.get_context('spawn'),
                             initializer=_worker_open,initargs=(path,identity)) as pool:
        pending=deque()
        try:
            while True:
                while len(pending)<workers*2:
                    rows=cursor.fetchmany(4)
                    if not rows:
                        break
                    pending.append((rows,pool.submit(_job,[(r['aid'],r['pgn'],r['fen']) for r in rows])))
                if not pending:
                    break
                rows,future=pending.popleft()
                for row,record in zip(rows,future.result(),strict=True):
                    if record is None:
                        record=_records(db,row['aid'],row['pgn'],row['pgn'] is None,row['fen'])
                    yield row,record
        finally:
            for _,task in pending:
                task.cancel()


def _names(db,schema):
    return {r[0] for r in db.execute(
        f"SELECT name FROM {schema}.sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def _disconnect_draft_targets(db):
    # A remembered destination also applies to a *new* quick match.
    # Disconnect it even when no active tournament points to that PGN.
    ui=db.execute("SELECT body FROM preferences WHERE name='ui'").fetchone()
    if ui:
        view=json.loads(ui[0])
        saved=view.get('autoPgn') if isinstance(view,dict) else None
        if isinstance(saved,dict) and (saved.get('path') or saved.get('enabled') or saved.get('remember')):
            db.execute("INSERT OR REPLACE INTO preferences VALUES('disconnected_auto_pgn',?)",(encode(saved),))
            view.pop('autoPgn')
            db.execute("UPDATE preferences SET body=? WHERE name='ui'",(encode(view),))
    draft=db.execute("SELECT body FROM preferences WHERE name='tournament_draft'").fetchone()
    if draft:
        body=json.loads(draft[0])
        value=body.get('value') if isinstance(body,dict) else None
        fields=value.get('fields') if isinstance(value,dict) else None
        if isinstance(fields,dict) and (fields.get('autoPgnEnabled') or fields.get('autoPgnPath') or fields.get('autoPgnRemember')):
            detached={k:v for k,v in fields.items() if k.startswith('autoPgn')}
            db.execute("INSERT OR REPLACE INTO preferences VALUES('disconnected_draft_pgn',?)",(encode(detached),))
            fields.update(autoPgnEnabled=False,autoPgnRemember=False,autoPgnPath='',autoPgnRecent='')
            db.execute("UPDATE preferences SET body=? WHERE name='tournament_draft'",(encode(body),))


def _refresh_session(db,source):
    # A pause, restart or a visit to a different screen can change only
    # activity, UI preferences or library discovery. These do not change the
    # report revision, so refresh them when resuming an interrupted copy.
    db.execute('BEGIN IMMEDIATE')
    try:
        for table in ('activity_sessions','activity_spans','profiles','pace_clock','pace_samples'):
            if table.startswith('pace_') and not all(
                conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",(table,)).fetchone()
                for conn in (db,source)):
                continue
            db.execute('DELETE FROM '+table)
            rows=source.execute('SELECT * FROM '+table)
            params=','.join('?' for _ in rows.description)
            db.executemany('INSERT INTO '+table+' VALUES('+params+')',rows)
        selected="name IN ('ui','tournament_draft','disconnected_auto_pgn','disconnected_draft_pgn')"
        db.execute('DELETE FROM preferences WHERE '+selected)
        db.executemany('INSERT INTO preferences VALUES(?,?)',
                       source.execute('SELECT name,body FROM preferences WHERE '+selected))
        _disconnect_draft_targets(db)
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _copy_metadata(db,src,identity,total):
    # Use only schema/trigger SQL from an empty local Store, never SQL supplied
    # by an imported workspace. Bulk loads regenerate counters exactly once.
    db.execute('ATTACH DATABASE ? AS old',(src.as_uri()+'?mode=ro',))
    try:
        db.execute('BEGIN IMMEDIATE')
        source_names=_names(db,'old')
        local_names=_names(db,'main')
        # Completed copies retain their tiny conversion checkpoint for restart
        # safety through the final verification/rename. It is never inherited.
        unknown=source_names-local_names-{'copy_state_v1','recovery_stamp_v1'}
        if unknown:
            raise ValueError('The source contains unsupported tables: '+', '.join(sorted(unknown)[:6]))
        skipped={'moves','logs','log_blocks','log_packing','log_backlog','outbox','exports',
                 'pgn_rebuild','game_records','game_archives','opening_catalog','run_settings',
                 'storage_jobs','pgn_links','pgn_targets','pgn_changes','rr_revisions',
                 'rr_revision_games','rr_pages','rr_payloads'}
        triggers=list(db.execute("SELECT name,sql FROM main.sqlite_schema WHERE type='trigger'"))
        for name,_ in triggers:
            db.execute(f'DROP TRIGGER main."{name}"')
        for name in sorted(local_names):
            if not re.fullmatch('[a-zA-Z_][a-zA-Z_0-9]*',name):
                raise ValueError('Unexpected workspace schema')
            db.execute(f'DELETE FROM main."{name}"')
            if name in skipped or name not in source_names:
                continue
            cols=[r[1] for r in db.execute(f'PRAGMA main.table_info("{name}")')]
            oldcols=[r[1] for r in db.execute(f'PRAGMA old.table_info("{name}")')]
            if set(cols)!=set(oldcols):
                raise ValueError('Open this workspace once in Engine Arena to complete its table upgrades first.')
            fields=','.join('"'+k+'"' for k in cols)
            db.execute(f'INSERT INTO main."{name}" ({fields}) SELECT {fields} FROM old."{name}"')
        for _,sql in triggers:
            db.execute(sql)
        if 'finder_blocks' not in source_names:
            from .game_finder import backfill
            backfill(db)
        archive.enable_guard(db)
        from .roster_history import copy_all
        if 'rr_revisions' in source_names:copy_all(db)
        if 'opening_catalog' in source_names:
            db.execute('INSERT INTO main.opening_catalog SELECT * FROM old.opening_catalog')
        for tid,raw in db.execute('SELECT id, settings FROM old.tournaments'):
            data=json.loads(raw)
            if '_opening_catalog' in data:
                # Already split: recheck every page before retaining it.
                expand(db,tid,data)
                prepared=raw
            else:
                prepared=serialize(db,tid,data,original_json=raw)
                if len(data['openings'])<=PAGE:
                    prepared=raw
            db.execute('UPDATE main.tournaments SET settings=? WHERE id=?',(prepared,tid))
        # A new workspace must not write into the original's external PGN
        # destinations. Retain their definitions for explicit reconnection.
        links=[dict(r) for r in db.execute('''SELECT l.tid,l.path,t.preset FROM old.pgn_links l
            JOIN old.pgn_targets t ON t.path=l.path''')]
        if links:
            db.execute("INSERT OR REPLACE INTO preferences VALUES('disconnected_pgn_links',?)",(encode(links),))
        _disconnect_draft_targets(db)
        player=db.execute("SELECT body FROM preferences WHERE name='player'").fetchone()
        if player:
            settings=json.loads(player[0])
            if settings.get('pgn_folder'):
                db.execute("INSERT OR REPLACE INTO preferences VALUES('disconnected_player_folder',?)",
                           (encode(settings['pgn_folder']),))
                settings['pgn_folder']=''
                db.execute("UPDATE preferences SET body=? WHERE name='player'",(encode(settings),))
        db.execute("INSERT OR REPLACE INTO preferences VALUES('archive_converted_v1','true')")
        db.execute('DELETE FROM main.sqlite_sequence')
        db.execute('INSERT INTO main.sqlite_sequence SELECT * FROM old.sqlite_sequence')
        db.execute('''CREATE TABLE copy_state_v1(workspace TEXT,revision INTEGER,total INTEGER,
                      last_id INTEGER,done INTEGER)''')
        db.execute('INSERT INTO copy_state_v1 VALUES(?,?,?,0,0)',(*identity,total))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.execute('DETACH DATABASE old')


def _sync(files,records):
    archive.sync_files(records)
    for f in files.values():
        f.flush()
        os.fsync(f.fileno())


def _write_data(db, source, folder, source_file, workers, notify, cancel):
    workspace_id, revision, total, last_id, done = db.execute('SELECT * FROM copy_state_v1').fetchone()
    if (workspace_id,revision)!=workspace(source):
        raise ValueError('The original workspace changed. Choose a fresh destination for a new copy.')
    writer=archive.Writer(folder/'arena.sqlite3')
    with ExitStack() as stack:
        files={}
        for stream in STREAMS:
            path=folder/(stream+'.pgn')
            rec=db.execute('SELECT offset FROM exports WHERE stream=?',(stream,)).fetchone()
            offset=rec[0] if rec else 0
            if path.is_symlink() or (offset and (not path.exists() or path.stat().st_size<offset)):
                raise ValueError('Incomplete PGN checkpoint. Choose another destination.')
            f=stack.enter_context(path.open('r+b' if path.exists() else 'xb'))
            f.truncate(offset)
            f.seek(offset)
            files[stream]=f
        iterator=_ordered(source,source_file,workers,last_id,(workspace_id,revision))
        stack.callback(iterator.close)
        while done<total:
            _cancelled(cancel)
            touched=set()
            latest={}
            db.execute('BEGIN IMMEDIATE')
            for row,record in itertools.islice(iterator,BATCH_GAMES):
                if record.aid!=row['aid'] or row['stream'] not in STREAMS:
                    raise BadRecord('Invalid PGN stream or attempt identity')
                file=writer.append(db,row['tid'],record,flush=False)
                touched.add(file)
                last_id=row['id']
                stream=row['stream']
                db.execute('INSERT INTO outbox(id,aid,stream,pgn) VALUES(?,?,?,NULL)',(last_id,row['aid'],stream))
                original=row['pgn'] if row['pgn'] is not None else archive.pgn_text(source,row['aid'],None)
                files[stream].write(original.encode('utf-8'))
                latest[stream]=last_id
                done+=1
            if not touched:
                raise BadRecord('A completed attempt is missing its parent or PGN record')
            _sync(files,touched)
            for name,at in latest.items():
                db.execute('INSERT OR REPLACE INTO exports VALUES(?,?,?)',(name,at,files[name].tell()))
            db.execute('UPDATE copy_state_v1 SET done=?,last_id=?',(done,last_id))
            db.commit()
            notify(phase='Packing completed games',copied=done,attempts=total,percent=round(100*done/max(total,1),2))
    if done!=total:
        raise BadRecord('The completed history count changed.')


def _verify(source,db):
    result={}
    for table in ('profiles','participants','tournaments','games','attempts','rc_games',
                  'aggregates','rankings','audit','outbox','rr_revisions','attempt_engines'):
        expected=source.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
        actual=db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]
        if expected!=actual:
            raise BadRecord(f'{table} count mismatch during conversion')
        result[table]=expected
    from .roster_history import count,verify
    result['rr_revision_games']=count(source)
    if result['rr_revision_games']!=verify(db):
        raise BadRecord('Roster revision game count mismatch during conversion')
    if result['outbox']!=db.execute('SELECT count(*) FROM game_records').fetchone()[0]:
        raise BadRecord('Converted attempt count mismatch')
    old_archived=(source.execute('SELECT coalesce(sum(plies),0),coalesce(sum(log_lines),0) FROM game_archives').fetchone()
                  if archive.supported(source) else (0,0))
    old_plies=source.execute('SELECT count(*) FROM moves').fetchone()[0]+old_archived[0]
    old_logs=source.execute('SELECT count(*) FROM logs').fetchone()[0]+old_archived[1]
    old_logs+=source.execute('SELECT coalesce(sum(lines),0) FROM log_blocks').fetchone()[0]
    moves,lines=db.execute('SELECT coalesce(sum(plies),0),coalesce(sum(log_lines),0) FROM game_archives').fetchone()
    if (moves,lines)!=(old_plies,old_logs):
        raise BadRecord('Move or diagnostic line counts differ. No copy was published.')
    if db.execute('PRAGMA foreign_key_check').fetchone() is not None:
        raise BadRecord('Invalid references in compact workspace')
    result.update(plies=moves,log_lines=lines)
    return result


def _new_target(path,source):
    if not path.is_absolute() or not path.name or path.name in ('.','..'):
        raise ValueError('Choose a new absolute workspace path')
    if path.name.endswith((' ','.')) or ':' in path.name or path.is_reserved():
        raise ValueError('Choose a regular folder name for the new workspace.')
    parent=path.parent.resolve(strict=True)
    if not parent.is_dir():
        raise ValueError('Choose an existing parent folder for the new workspace.')
    target=parent/path.name
    if target.exists() or target.is_symlink() or target.is_relative_to(source):
        raise ValueError('Choose a new, separate workspace folder outside the current data folder.')
    return target


def _check_stage(folder):
    # Staging checkpoints are local workspaces. Do not follow reparse points
    # or overwrite a hard link to a file elsewhere when resuming a copy.
    archive.validate_folder(folder)
    for path in folder.rglob('*'):
        archive.validate_folder(path)
        if not path.is_dir() and (not path.is_file() or path.stat().st_nlink!=1):
            raise ValueError('Unexpected linked file in the staged workspace. Choose a new folder.')


def _copy_assets(src,temp,cancel):
    from .pieces import FILES
    copied=0
    files=[]
    # The desktop startup language is outside SQLite. Only recognize the
    # short language token, never a link or arbitrary files in the root.
    locale=src/'language.txt'
    if locale.is_file() and not locale.is_symlink() and locale.stat().st_size<=32:
        files.append(locale)
    root=src/'pieces'
    if root.is_dir():
        archive.validate_folder(root)
        for directory in root.glob('custom-*'):
            if not directory.is_dir() or not re.fullmatch('custom-[0-9a-f]{32}',directory.name):
                continue
            archive.validate_folder(directory)
            files.extend(directory/name for name in [*FILES,'name.txt'])
    player=src/'PlayerArena'
    if player.is_dir():
        archive.validate_folder(player)
        for name in ('PGN','In progress'):
            folder=player/name
            archive.validate_folder(folder)
            files.extend(p for p in folder.glob('*.pgn') if re.fullmatch('[0-9a-f]{32}',p.stem))
    for original in files:
        _cancelled(cancel)
        if not original.is_file():
            continue
        if original.is_symlink():
            raise ValueError('Cannot follow a link to a custom piece or player game.')
        dest=temp/original.relative_to(src)
        dest.parent.mkdir(parents=True,exist_ok=True)
        with original.open('rb') as inp,dest.open('wb') as out:
            shutil.copyfileobj(inp,out,length=1024*1024)
            out.flush()
            os.fsync(out.fileno())
        copied+=1
    return copied


@contextmanager
def offline_lock(source):
    """A read-only exclusive check for the standalone worker command."""
    path=Path(source)/'writer.lock'
    if not path.is_file() or path.is_symlink():
        raise ValueError('Open the source workspace once in Engine Arena, then close it before copying.')
    with path.open('rb') as f:
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBRLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('Close the original workspace before using the standalone copy command.') from exc
        yield


def _check_eligible(db):
    for sql in ("SELECT 1 FROM tournaments WHERE state IN ('running','draining')",
                "SELECT 1 FROM attempts WHERE ended IS NULL",
                "SELECT 1 FROM experiments WHERE state='running'",
                "SELECT 1 FROM player_games WHERE state IN ('starting','playing')",
                "SELECT 1 FROM events WHERE state='running'",
                "SELECT 1 FROM queue_control WHERE mode IN ('running','finish_current')",
                "SELECT 1 FROM storage_jobs"):
        if db.execute(sql+' LIMIT 1').fetchone():
            raise ValueError('Pause and drain all play, queues and maintenance before creating a compact copy.')
    if db.execute('SELECT count(*) FROM attempts').fetchone()[0]!=db.execute('SELECT count(*) FROM outbox').fetchone()[0]:
        raise BadRecord('Source has incomplete result records. Reopen it for recovery first.')


def convert(source_folder, destination, *, workers=4, notify=lambda **values:None, cancel=None):
    """Called with a drained, locked source. Never start engines in the copy."""
    src=Path(source_folder).resolve(strict=True)
    original=src/'arena.sqlite3'
    if not original.is_file() or original.is_symlink() or (src/MARKER).exists():
        raise ValueError('Choose a complete source workspace with its original database.')
    workers=max(1,min(int(workers),8))
    target=_new_target(Path(destination),src)
    temp=target.with_name(target.name+'.ea-building')
    if temp.is_symlink() or (hasattr(temp,'is_junction') and temp.is_junction()):
        raise ValueError('The temporary workspace must not be a link.')
    marker=temp/MARKER
    started=time.monotonic()
    with closing(connect(original)) as source:
        _check_eligible(source)
        identity=workspace(source)
        total=source.execute('SELECT count(*) FROM outbox').fetchone()[0]
        stamp={'source':str(original),'id':identity[0],'revision':identity[1],'count':total}
        if not temp.exists():
            temp.mkdir()
            with marker.open('x',encoding='utf8') as fp:
                fp.write(encode(stamp));fp.flush();os.fsync(fp.fileno())
            with closing(Store(temp,_checking_copy=True)):
                pass
        elif (not marker.is_file() or marker.is_symlink() or
              json.loads(marker.read_text(encoding='utf8'))!=stamp):
            raise ValueError('Destination staging folder already exists or source changed. Choose a new folder.')
        else:
            _check_stage(temp)
        file=temp/'arena.sqlite3'
        if not file.is_file() or file.is_symlink():
            raise ValueError('Incomplete staging folder. Choose another destination.')
        with closing(sqlite3.connect(file.as_uri(),uri=True,isolation_level=None,timeout=30)) as db:
            db.row_factory=sqlite3.Row
            archive.register(db)
            db.execute('PRAGMA cache_size=-49152')
            db.execute('PRAGMA synchronous=FULL')
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='copy_state_v1'").fetchone():
                notify(phase='Copying tournaments and ratings',percent=0,attempts=total,copied=0)
                if db.execute('SELECT 1 FROM tournaments LIMIT 1').fetchone():
                    raise ValueError('Destination is not a new workspace')
                _copy_metadata(db,original,identity,total)
            else:
                _refresh_session(db,source)
            _write_data(db,source,temp,original,workers,notify,cancel)
            _cancelled(cancel)
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            notify(phase='Checking results, moves and diagnostics',percent=None)
            counts=_verify(source,db)
            disconnected=db.execute("SELECT count(*) FROM preferences WHERE name IN ('disconnected_pgn_links',"
                                    "'disconnected_player_folder','disconnected_auto_pgn','disconnected_draft_pgn')").fetchone()[0]
        assets=_copy_assets(src,temp,cancel)
        previous=src/'deletions.sqlite3'
        if previous.exists():
            with closing(connect(previous)) as history, closing(sqlite3.connect(temp/'deletions.sqlite3')) as dest:
                history.backup(dest)
        _cancelled(cancel)
        notify(phase='Verifying compact copy and recovery files',percent=None)
        with closing(Store(temp,_checking_copy=True)) as store:
            if store.failure:
                raise SavingError(store.failure)
            _cancelled(cancel)
            store.progress_callback=lambda data: notify(phase='Recovery copy: '+data['phase'],percent=data['percent'])
            store.backup_cancel=cancel
            try:
                store.backup()
            except SavingError:
                _cancelled(cancel)
                raise
            stats=store.backup_state.copy()
        _cancelled(cancel)
        with closing(connect(original)) as fresh:
            if workspace(fresh)!=identity:
                raise ValueError('The original workspace changed before verification. Choose a new folder.')
    from .archive_recovery import files_size
    report={'counts':counts,'elapsed_seconds':round(time.monotonic()-started,3),
            'original_bytes':original.stat().st_size+files_size(src/'records'),
            'database_bytes':file.stat().st_size,'recovery_bytes':stats['size_bytes'],
            'records_bytes':files_size(temp/'records'),'copied_assets':assets,
            'external_outputs_disconnected':bool(disconnected),'report_version':1}
    with (temp/'copy-report.json').open('w',encoding='utf8') as fp:
        fp.write(encode(report))
        fp.flush()
        os.fsync(fp.fileno())
    # Readers ignore a staging folder until all files are durable and verified.
    # Windows refuses to replace an existing directory with rename().
    if target.exists():
        raise ValueError('The destination now exists. The original was not changed.')
    temp.rename(target)
    (target/MARKER).unlink()
    notify(phase='Compact copy ready',percent=100,attempts=total,copied=total,destination=str(target))
    return report
