"""Opt-in workspace free-space limit, independent of tournament time controls."""
import asyncio
import shutil
import time

GIB=1024**3
STOP_NOTE='Free space fell below the workspace reserve. Review disk space before resuming.'
UNKNOWN_NOTE='Free space could not be measured. Check the workspace drive before resuming.'


def available(folder):
    return shutil.disk_usage(folder).free


class Reserve:
    def __init__(self):
        self.limit=0
        self.due=0.
        self.reading=None

    async def low(self,store):
        limit=store.storage_settings.get('reserve_gib',0)*GIB
        if not limit:
            self.limit=0
            self.reading=None
            return False
        if limit!=self.limit or time.monotonic()>=self.due:
            try:free=await asyncio.to_thread(available,store.folder)
            except OSError:free=None
            self.limit=limit
            self.due=time.monotonic()+2
            self.reading={'threshold':limit,'free':free,'low':free is None or free<limit}
        return bool(self.reading and self.reading['low'])


def drain(store,live,reading):
    """Stop only new allocations. Never cancel, adjudicate, or requeue an active game."""
    from . import events,tournament_queue
    note=UNKNOWN_NOTE if reading['free'] is None else STOP_NOTE
    active=store.rows("SELECT id,state FROM tournaments WHERE state IN ('running','draining')")
    if tournament_queue.control(store)['mode'] in ('running','finish_current'):
        tournament_queue.hold(store,note)
    events.hold(store,note)
    if not active:return
    with store.tx():
        for t in active:
            state='draining' if t['id'] in live else 'paused'
            if t['state']==state:continue
            store.db.execute("""UPDATE tournaments SET state=?,
                      note=CASE WHEN note='' AND ? THEN ? ELSE note END WHERE id=?""",
                      (state,t['state']=='running',note,t['id']))
            if t['state']=='running':
                store.audit(t['id'],'space_reserve_pause',reading)
