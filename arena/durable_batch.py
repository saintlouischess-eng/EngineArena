"""Bounded group commits for independent boards.

Every caller still waits for its transaction to be durable. A chess clock is
never running while the previous move of that game waits on this queue.
"""
from __future__ import annotations

import asyncio
from collections import deque
import math
import time


class DurableBatch:
    def __init__(self, db, method, *, limit=64, delay=0):
        self.db=db
        self.method=method
        self.limit=limit
        self.delay=delay
        self.queue=deque()
        self.task=None
        self.committed=0
        self.batches=0
        self.failed=0
        self.wait=deque(maxlen=512)
        self.max_pending=0

    async def save(self, *row):
        future=asyncio.get_running_loop().create_future()
        self.queue.append((row,future,time.perf_counter()))
        self.max_pending=max(self.max_pending,len(self.queue))
        if self.task is None or self.task.done():
            self.task=asyncio.create_task(self._flush())
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            # Do not race an interrupted-game result against an uncommitted move.
            await future
            raise

    async def _flush(self):
        while self.queue:
            # At high concurrency, never add an artificial delay to a backlog.
            if len(self.queue)<self.limit:
                await asyncio.sleep(self.delay if len(self.queue)==1 else 0)
            batch=[self.queue.popleft() for _ in range(min(self.limit,len(self.queue)))]
            try:
                rows=await self.db.call(self.method,[v for v,_,_ in batch])
                if rows is None:
                    rows=[None]*len(batch)
                if len(rows)!=len(batch):
                    raise RuntimeError('Incorrect result count in a durable game batch')
            except Exception as exc:
                self.failed+=len(batch)
                for _,f,_ in batch:
                    if not f.done():
                        f.set_exception(exc)
            else:
                now=time.perf_counter()
                self.committed+=len(batch)
                self.batches+=1
                self.wait.extend(now-at for _,_,at in batch)
                for (_,f,_),value in zip(batch,rows):
                    if not f.done():
                        f.set_result(value)

    async def drain(self):
        if self.task is not None:
            await asyncio.shield(self.task)

    def status(self):
        values=sorted(self.wait)
        def percentile(p):
            return round(1000*values[math.ceil(len(values)*p)-1],2) if values else None
        return dict(pending=len(self.queue),committed=self.committed,batches=self.batches,
                    failed=self.failed,high_water=self.max_pending,
                    p50_ms=percentile(.5),p95_ms=percentile(.95),samples=len(values))
