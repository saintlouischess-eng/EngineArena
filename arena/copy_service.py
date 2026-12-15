"""User-initiated storage operations outside the chess and database actors."""
from __future__ import annotations

import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import threading
import time

from . import compact_copy
from .archive_recovery import check_set
from .game_archive import supported
from .record_codec import BadRecord
from .storage import ensure_idle, snapshots


def _check(cancel):
    if cancel.is_set():
        raise InterruptedError('Stopped by request')


def verify_folder(folder,notify,cancel):
    """A read-only audit. No self-repair and no new recovery image."""
    started=time.perf_counter()
    paths=[folder/'arena.sqlite3',*snapshots(folder)]
    files=attempts=moves=lines=verified=0
    for i,path in enumerate(paths):
        _check(cancel)
        primary=i==0
        notify(phase='Checking workspace' if primary else 'Checking recovery copy',
               percent=round(100*i/len(paths),1),checked=i,to_check=len(paths))
        with closing(compact_copy.connect(path)) as db:
            from .storage import verification_cache
            verification_cache(db)
            db.set_progress_handler(lambda: int(cancel.is_set()),8192)
            try:
                if db.execute('PRAGMA integrity_check(1)').fetchone()[0]!='ok' or db.execute('PRAGMA foreign_key_check').fetchone():
                    raise BadRecord('Database verification failed for '+path.name)
                if not primary:
                    from .session_backup import verify as verify_session
                    verify_session(path,db)
                if supported(db):
                    from .roster_history import verify
                    verify(db)
                    if db.execute('''SELECT 1 FROM outbox o LEFT JOIN game_records r ON r.aid=o.aid
                                    WHERE o.pgn IS NULL AND r.aid IS NULL LIMIT 1''').fetchone():
                        raise BadRecord('A recorded PGN is missing from '+path.name)
                    if db.execute('''SELECT 1 FROM game_records r LEFT JOIN game_archives a ON r.archive=a.id
                         LEFT JOIN attempts x ON x.id=r.aid LEFT JOIN games g ON g.id=x.gid
                         WHERE a.id IS NULL OR x.ended IS NULL OR g.tid IS NOT a.tid OR
                               r.start<40 OR r.stop>a.size LIMIT 1''').fetchone():
                        raise BadRecord('Invalid completed game references in '+path.name)
                    summary=db.execute('''SELECT count(*),coalesce(sum(attempts),0),
                              coalesce(sum(plies),0),coalesce(sum(log_lines),0)
                              FROM game_archives''').fetchone()
                    if (summary[1]!=db.execute('SELECT count(*) FROM game_records').fetchone()[0] or
                        db.execute('''SELECT 1 FROM game_archives a LEFT JOIN
                              (SELECT archive,count(*) games,sum(plies) moves,sum(lines) logs
                               FROM game_records GROUP BY archive) g ON g.archive=a.id
                              WHERE a.attempts IS NOT g.games OR a.plies IS NOT g.moves OR
                                    a.log_lines IS NOT g.logs LIMIT 1''').fetchone()):
                        raise BadRecord('Completed game counters do not match in '+path.name)
                    files+=summary[0]
                    if primary:
                        attempts,moves,lines=summary[1:]
                    notify(phase='Checking game history',percent=None)
                    check_set(db,path,force=True,cancel=cancel.is_set,
                              progress=lambda done,total:notify(phase='Checking game history',
                                  percent=round(100*(i+done/total)/len(paths),1)))
                verified+=1
            except sqlite3.OperationalError:
                _check(cancel)
                raise
    return dict(verified_databases=verified,verified_archives=files,archived_attempts=attempts,
                archived_plies=moves,archived_lines=lines,elapsed_seconds=round(time.perf_counter()-started,2))


class StorageOperation:
    def __init__(self,runner):
        self.runner=runner
        self.cancel=None
        self.last_copy=None

    def stop(self):
        if self.cancel is not None:
            self.cancel.set()
            return True
        return False

    async def start(self,body):
        runner=self.runner
        db=runner.db
        store=db.store
        action=body['action']
        if action not in ('compact','verify'):
            raise ValueError('Choose compact or verify')
        destination=None
        if action=='compact':
            if not isinstance(body.get('destination'),str) or not body['destination'].strip():
                raise ValueError('Select a new destination folder.')
            destination=compact_copy._new_target(Path(body['destination'].strip()),store.folder)
        async with runner.lifecycle_lock:
            if (runner.maintenance or runner.tasks or runner.external_resources or
                    (runner.experiment_task and not runner.experiment_task.done()) or
                    (runner.storage_task and not runner.storage_task.done())):
                raise ValueError('Pause and drain all play and maintenance first.')
            if action=='compact' and store.failure:
                raise ValueError('Resolve the current saving failure before copying.')
            await asyncio.get_running_loop().run_in_executor(db.executor,ensure_idle,store)
            self.cancel=threading.Event()
            store.maintenance_state=dict(busy=True,action=action,phase='Preparing workspace',percent=0,
                                         destination=str(destination) if destination else '',error='')
            runner.maintenance=True
            runner.storage_task=asyncio.create_task(self._run(action,destination,self.cancel))
        return {'started':True}

    async def _run(self,action,destination,cancel):
        runner=self.runner
        store=runner.db.store
        started=time.perf_counter()

        def notify(**data):
            store.maintenance_state={**store.maintenance_state,**data,
                                     'elapsed_seconds':round(time.perf_counter()-started,2)}

        try:
            async with runner.lifecycle_lock:
                if runner.backup_task:
                    await runner.backup_task
                    runner.backup_task=None
                await runner.pool.activate(None)
                if runner.tasks or runner.external_resources:
                    raise ValueError('Play started before storage maintenance. Pause and drain first.')
                _check(cancel)
                if action=='compact':
                    report=await asyncio.to_thread(compact_copy.convert,store.folder,destination,
                                                   notify=notify,cancel=cancel.is_set)
                    self.last_copy=str(destination)
                    notify(phase='Compact copy ready',percent=100,report=report)
                else:
                    report=await asyncio.to_thread(verify_folder,store.folder,notify,cancel)
                    notify(phase='Verification complete',percent=100,report=report)
        except InterruptedError:
            notify(phase='Copy paused' if action=='compact' else 'Verification stopped',
                   stopped=True,percent=None)
        except Exception as exc:
            notify(phase='Failed',error=str(exc),percent=None)
        finally:
            self.cancel=None
            runner.maintenance=False
            notify(busy=False)
