"""Independent scheduling witnesses. Never used to set clocks or decide a game."""
import asyncio
import datetime
import multiprocessing
import threading
import time

PERIOD = .05
GAP = .25
# Windows x64 aligned integers. Single writer per ring, no locks in a referee
# or in a child that could be suspended, terminated or blocked on the GIL.
CAP = 512
SIZE = 4 + 2 * CAP


def beat(buf, now):
    last = buf[1]
    if not last:
        buf[2] = now
    if last and now - last >= 250_000_000:
        buf[0] += 1  # odd while publishing
        n = buf[3]
        pos = 4 + 2 * (n % CAP)
        buf[pos], buf[pos+1] = last, now
        buf[3] = n + 1
        buf[1] = now
        buf[0] += 1
    else:
        buf[1] = now


def witness(buf):
    """One independent process for the entire worker, no workspace access."""
    parent = multiprocessing.parent_process()
    while parent.is_alive():
        beat(buf, time.perf_counter_ns())
        time.sleep(PERIOD)


def snapshot(buf, now, alive=True):
    if not alive or not buf[2]:
        return None, []
    for _ in range(4):
        serial = buf[0]
        if serial % 2:
            continue
        count, last = buf[3], buf[1] / 1e9
        gaps = []
        for idx in range(max(0, count - CAP), count):
            pos = 4 + 2 * (idx % CAP)
            gaps.append((buf[pos] / 1e9, buf[pos+1] / 1e9))
        if buf[0] == serial:
            first = buf[2] / 1e9 if count <= CAP else gaps[0][0]
            # A referee may wake before the witness does. Use only the
            # interval already observed, never assume a future recovery.
            if now - last >= GAP:
                gaps.append((last, now))
            return first, gaps
    return None, []


def classify(searches, samples, offset, failed=False):
    """Intersect late wake intervals with *charged* searches, not GUI delays."""
    if not searches:
        return None
    complete = all(start is not None and start <= searches[0][0] for start,_ in samples.values())
    events = []
    total = 0
    worst = 0
    # Observed gaps include a normal sampling period. Exclude it from the
    # overlap, even if two probes had slightly different wake schedules.
    def intervals(key):
        return [(a + PERIOD, b) for a,b in samples[key][1]]
    worker, external, loop = map(intervals, ('worker','external','loop'))
    # Only rare missed heartbeats enter this loop. No per-move SQL writes.
    for source, gaps in [('worker',worker),('external',external),('loop',loop)]:
        for a,b in gaps:
            for start,end,ply,side,terminal in searches:
                lo,hi = max(a,start),min(b,end)
                if hi <= lo:
                    continue
                if source == 'loop' and not terminal:
                    continue
                kind = source
                if source == 'worker':
                    common = [(max(lo,u),min(hi,v)) for u,v in external]
                    shared = max(common,key=lambda pair:pair[1]-pair[0],default=(0,0))
                    if shared[1]-shared[0] >= .1:
                        kind = 'shared'
                rank = {'loop':1,'external':2,'worker':3,'shared':4}[kind]
                worst = max(worst,rank)
                total += 1
                event = dict(kind=kind,ply=ply,side=side,terminal=terminal,
                             utc=datetime.datetime.fromtimestamp(lo+offset,datetime.timezone.utc).isoformat(timespec='milliseconds'),
                             overlap_ms=round((hi-lo)*1000,2),gap_ms=round((b-a+PERIOD)*1000,2))
                if kind=='shared':
                    event['shared_ms']=round((shared[1]-shared[0])*1000,2)
                events.append(event)
    if not events and not failed:
        return None
    events.sort(key=lambda e:(e['terminal'],e['kind']=='shared',e['overlap_ms']),reverse=True)
    return dict(version=1,complete=complete,events=events[:16],observations=total,
                kind=('clear' if complete else 'unknown','loop','external','worker','shared')[worst])


class DelayWatch:
    def __init__(self):
        self.worker = [0]*SIZE
        self.loop = [0]*SIZE
        self.external = [0]*SIZE
        self.stop = threading.Event()
        self.thread = self.process = self.timer = None
        self.error = False

    def start(self):
        loop = asyncio.get_running_loop()
        def pulse():
            beat(self.loop,time.perf_counter_ns())
            self.timer = loop.call_later(PERIOD,pulse)
        def sample():
            while not self.stop.is_set():
                beat(self.worker,time.perf_counter_ns())
                self.stop.wait(PERIOD)
        pulse()
        try:
            self.thread = threading.Thread(target=sample,name='Clock witness',daemon=True)
            self.thread.start()
            ctx = multiprocessing.get_context('spawn')
            self.external = ctx.RawArray('q',SIZE)
            child = ctx.Process(target=witness,args=(self.external,),daemon=True,name='Arena clock witness')
            child.start()
            self.process = child
        except Exception:
            self.error = True  # A blocked probe must never stop play.

    def state(self):
        try:
            if self.error or not self.process or not self.process.is_alive() or not self.thread.is_alive():
                return 'unavailable'
            if not self.external[1]:
                return 'starting' if time.perf_counter()-self.loop[2]/1e9<5 else 'unavailable'
            return 'active'
        except Exception:
            return 'unavailable'

    def review(self, searches, failed):
        try:
            now = time.perf_counter()
            return classify(searches,dict(worker=snapshot(self.worker,now,bool(self.thread and self.thread.is_alive())),
                                          external=snapshot(self.external,now,self.state()=='active'),
                                          loop=snapshot(self.loop,now)),time.time()-now,failed)
        except Exception:
            self.error = True
            return dict(version=1,complete=False,kind='unknown',events=[],observations=0) if failed else None

    def close(self):
        if self.timer:
            self.timer.cancel()
        self.stop.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1)
        if self.process:
            if self.process.is_alive():
                self.process.terminate()
            self.process.join(timeout=2)
            if not self.process.is_alive():
                self.process.close()
            self.process = None
