"""Small startup diagnostics; no database contents or session tokens are logged."""
import json
import os
from pathlib import Path
import time


class StartupProgress:
    def __init__(self,folder):
        self.started=time.monotonic()

    def __call__(self,phase):
        print('ARENA_STARTUP '+json.dumps({'phase':phase,'seconds':round(time.monotonic()-self.started,3)}),flush=True)

    def history(self,done,total):
        self._advance('Verifying completed game history',done,total)

    def restore(self,done,total):
        self._advance('Restoring completed game history',done,total)

    def _advance(self,phase,done,total):
        try:
            print('ARENA_STARTUP '+json.dumps({'phase':phase,
                  'seconds':round(time.monotonic()-self.started,3),'percent':round(done*100/total,1)}),flush=True)
        except OSError:
            pass


def desktop_defer_request():
    marker = os.environ.get('ENGINE_ARENA_DEFER_CHECK_FILE')
    if not marker:
        return None
    path = Path(marker)
    next_poll = 0.0

    def requested():
        nonlocal next_poll
        current = time.monotonic()
        if current < next_poll:
            return False
        next_poll = current + 0.15
        return path.is_file()

    return requested


def write_ready(path,info):
    path=Path(path)
    temporary=path.with_name(path.name+'.tmp')
    try:
        with temporary.open('w',encoding='utf-8') as output:
            json.dump(info,output);output.flush();os.fsync(output.fileno())
        os.replace(temporary,path)
    finally:
        temporary.unlink(missing_ok=True)
