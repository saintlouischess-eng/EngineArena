"""Combined production for open workers on one Windows account.

Every workspace owns its history. The local shared file is a disposable
aggregate cache, independent of the CPU lease database. No games, paths,
engine identities, credentials, or rating information leave the worker.
"""
import asyncio
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
import hashlib
import json
import logging
import math
import sqlite3
import threading
import time

from . import pace
from .cpu_pool import alive
from .cpu_usage import CpuUsage

INTERVAL = 5
STALE = 45
LOG = logging.getLogger(__name__)


def observe(store, reset=False):
    """Runs on the database actor. Capture committed changes, never read PGNs.

    A read transaction pins the initial WAL snapshot before the writer
    resumes. Later changes accumulate in connection-local temp tables and
    automatically roll back with a failed transaction. Rebuild on unusual
    destructive changes (including a whole tournament deletion).
    """
    db = store.db
    if not getattr(store, '_production_ready', False):
        db.executescript("""
          CREATE TEMP TABLE IF NOT EXISTS production_delta(minute INTEGER, delta INTEGER);
          CREATE TEMP TRIGGER IF NOT EXISTS production_change
          AFTER UPDATE OF invalid,official ON main.games
          WHEN OLD.official IS NOT NEW.official OR OLD.invalid IS NOT NEW.invalid BEGIN
            INSERT INTO production_delta SELECT
                (SELECT CAST(ended / 60 AS INTEGER) FROM attempts WHERE id=OLD.official),-1
                WHERE OLD.official IS NOT NULL AND OLD.invalid=0;
            INSERT INTO production_delta SELECT
                (SELECT CAST(ended / 60 AS INTEGER) FROM attempts WHERE id=NEW.official),1
                WHERE NEW.official IS NOT NULL AND NEW.invalid=0;
          END;
          CREATE TEMP TRIGGER IF NOT EXISTS production_remove
          BEFORE DELETE ON main.games WHEN OLD.official IS NOT NULL AND OLD.invalid=0 BEGIN
            INSERT INTO production_delta VALUES(NULL,0);
          END;
          CREATE TEMP TRIGGER IF NOT EXISTS production_add
          AFTER INSERT ON main.games WHEN NEW.official IS NOT NULL AND NEW.invalid=0 BEGIN
            INSERT INTO production_delta VALUES(NULL,0);
          END;
        """)
        store._production_ready = True
        reset = True
    total = db.execute('SELECT coalesce(sum(n),0) FROM game_counts WHERE invalid=0 AND has_official=1').fetchone()[0]
    delta = dict(db.execute('SELECT minute,sum(delta) FROM production_delta GROUP BY minute'))
    rates = {}
    states = []
    clocks = set()
    for tid, state, slots, budget, clock in db.execute("""
        SELECT t.id,t.state,json_extract(s.body,'$.concurrency'),coalesce(json_extract(s.body,'$.cpu_budget'),0),
               json_extract(s.body,'$.time_control')
        FROM tournaments t JOIN run_settings s ON t.id=s.tid WHERE t.state IN ('running','draining')"""):
        states.append(state)
        tc = json.loads(clock) if clock else {}
        if tc.get('kind')=='fischer':
            seconds = tc['seconds']
            clocks.add((f'{seconds/60:g}m' if seconds%60==0 else f'{seconds:g}s') + f" + {tc.get('increment',0):g}s")
        else:
            clocks.add('')
        if state != 'running':
            continue
        h = pace.history(store, dict(id=tid,settings=dict(concurrency=slots,cpu_budget=budget)))
        basis = h.get('forecast')
        rates[tid] = (basis['rate'] if basis and basis['games'] >= 2 and basis['seconds'] >= 10 else None)
    reader = None
    if not states and db.execute("SELECT 1 FROM tournaments WHERE state='paused' LIMIT 1").fetchone():
        states.append('paused')
    if delta:
        db.execute('DELETE FROM production_delta')
    if reset or None in delta:
        reader = sqlite3.connect(store.path.as_uri()+'?mode=ro', uri=True, check_same_thread=False,timeout=1)
        try:
            reader.execute('PRAGMA query_only=ON')
            reader.execute('PRAGMA cache_size=-24576')
            reader.execute('BEGIN')
            reader.execute('SELECT 1 FROM workspace_version LIMIT 1').fetchone()
        except BaseException:
            reader.close()
            raise
    return total, delta, reader, rates, states, clocks


def calendar_hour(minute):
    # Group by local clock hour while preserving both hours when clocks fall back.
    dt = datetime.fromtimestamp(minute*60)
    return minute - dt.minute


class History:
    def __init__(self):
        self.hours = Counter()
        self.recent = Counter()
        self.total = 0
        self.changed = set()
        self.reset = True
        self.rebuilt = False
        self.last = None

    def add(self, minute, amount, cutoff):
        hour = calendar_hour(minute)
        self.hours[hour] += amount
        self.changed.add(hour)
        self.total += amount
        if minute >= cutoff:
            self.recent[minute] += amount

    def update(self, sample, now, stopped):
        total, delta, reader = sample[:3]
        minute = int(now//60)
        cutoff = minute-7*1440
        if reader is not None:
            with closing(reader):
                reader.set_progress_handler(lambda: int(stopped.is_set()), 8000)
                self.hours.clear()
                self.recent.clear()
                self.changed.clear()
                self.total = 0
                for stamp, count in reader.execute("""
                    SELECT CAST(a.ended/60 AS INTEGER),count(*) FROM games g NOT INDEXED
                    JOIN attempts a ON g.official=a.id AND g.id=a.gid
                    WHERE g.invalid=0 AND g.official IS NOT NULL AND a.ended IS NOT NULL
                    GROUP BY 1"""):
                    self.add(stamp,count,cutoff)
                self.rebuilt = True
        else:
            for stamp, change in delta.items():
                if change:
                    self.add(stamp,change,cutoff)
        if self.total != total or any(self.hours[h]<0 for h in self.changed):
            raise ValueError('Saved totals changed while counting')
        self.reset = False
        if self.last != minute:
            self.recent = Counter({m:v for m,v in self.recent.items() if m>=cutoff and v>0})
        if self.last is not None and self.last > minute:
            self.reset = True
        self.last = minute
        # Use whole minutes for comparable 60-minute, 24-hour and seven-day intervals.
        return {k:sum(v for m,v in self.recent.items() if minute-width <= m < minute)
                for k,width in [('last_hour',60),('last_day',1440),('last_week',10080)]}


def bounds(stamp):
    local = datetime.fromtimestamp(stamp)
    day = local.replace(hour=0,minute=0,second=0,microsecond=0)
    week = day-timedelta(days=(day.weekday()+1)%7)
    return day, week, (day+timedelta(days=1)).timestamp(), (week+timedelta(days=7)).timestamp()


def forecast(rate, stamp, today, week):
    if rate is None:
        return None
    _,_,day_end,week_end = bounds(stamp)
    return dict(day=round(rate*24), week=round(rate*168), month=round(rate*720),
                year=round(rate*8760), end_day=today+round(rate*(day_end-stamp)/3600),
                end_week=week+round(rate*(week_end-stamp)/3600))


def summarize(rows, stamp, usage):
    today, sunday, _, _ = bounds(stamp)
    day = today.date()
    dates = [(day-timedelta(days=i)).isoformat() for i in reversed(range(30))]
    workspaces = []
    hours = Counter()
    days = Counter()
    current = calendar_hour(int(stamp//60))
    for name, body, hourly in rows:
        counts = Counter()
        for hour,count in hourly.items():
            if count:
                counts[datetime.fromtimestamp(hour*60).date().isoformat()] += count
        hours.update(hourly)
        days.update(counts)
        row = dict(body, name=name, today=counts[dates[-1]], yesterday=counts[dates[-2]],
                   week=sum(counts[s] for s in dates if s>=sunday.date().isoformat()),
                   month=sum(v for s,v in counts.items() if s[:7]==dates[-1][:7]),
                   year=sum(v for s,v in counts.items() if s[:4]==dates[-1][:4]),
                   series=[counts[s] for s in dates])
        row['forecast'] = forecast(row['rate'],stamp,row['today'],row['week'])
        workspaces.append(row)
    totals = {key:sum(r[key] for r in workspaces) for key in (
        'today','yesterday','week','month','year','last_hour','last_day','last_week','running','cpus','total')}
    rates = [r['rate'] for r in workspaces]
    rate = sum(rates) if all(x is not None for x in rates) else None
    totals.update(rate=rate,forecast=forecast(rate,stamp,totals['today'],totals['week']),
                  series=[days[s] for s in dates])
    for row in [totals]+workspaces:
        row['efficiency'] = row['rate']/row['cpus'] if row['cpus'] and row['rate'] else None
        row['share'] = row['last_day']/totals['last_day'] if totals['last_day'] else None
        row['week_share'] = row['last_week']/totals['last_week'] if totals['last_week'] else None
    def record(items):
        return max(((n,k) for k,n in items if n>0),default=None)
    best_day = record((s,n) for s,n in days.items() if s<dates[-1])
    best_hour = record((m*60,n) for m,n in hours.items() if m<current)
    return dict(updated=stamp, rows=workspaces, totals=totals, cpu=usage, dates=dates,
                week_start=sunday.date().isoformat(), best_day=best_day, best_hour=best_hour)



class Exchange:
    """Only aggregate hourly counts and a small heartbeat per open workspace."""
    def __init__(self, pool, identity):
        self.path = pool.path.with_name('production-v1.sqlite3')
        self.owner = pool.owner
        self.pid, self.created, self.name = pool.pid, pool.created, pool.name
        self.label = self.name
        self.key = hashlib.sha256(str(identity).encode()).hexdigest()
        self.initialized = False

    def connect(self):
        db = sqlite3.connect(self.path,timeout=1,isolation_level=None)
        try:
            if not self.initialized:
                db.execute('PRAGMA journal_mode=WAL')
                db.executescript("""
                  CREATE TABLE IF NOT EXISTS feeds(
                    owner TEXT PRIMARY KEY, workspace TEXT, pid INTEGER, born REAL,
                    name TEXT, stamp REAL, summary TEXT
                  ) WITHOUT ROWID;
                  CREATE TABLE IF NOT EXISTS hours(
                    owner TEXT, hour INTEGER, games INTEGER, PRIMARY KEY(owner,hour)
                  ) WITHOUT ROWID;
                """)
                self.initialized = True
            return db
        except BaseException:
            db.close()
            raise

    @staticmethod
    def remove(db,owner):
        db.execute('DELETE FROM hours WHERE owner=?',(owner,))
        db.execute('DELETE FROM feeds WHERE owner=?',(owner,))

    def close(self):
        if self.initialized:
            with closing(self.connect()) as db:
                db.execute('BEGIN IMMEDIATE')
                self.remove(db,self.owner)
                db.commit()

    def publish(self, history, body, stamp, usage):
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            if history.rebuilt or not body.get('ready',True):
                self.remove(db,self.owner)
            db.executemany('INSERT OR REPLACE INTO hours VALUES(?,?,?)',
                           ((self.owner,h,history.hours[h]) for h in history.changed))
            db.execute('INSERT OR REPLACE INTO feeds VALUES(?,?,?,?,?,?,?)',
                       (self.owner,self.key,self.pid,self.created,self.name,stamp,json.dumps(body,allow_nan=False)))
            db.commit()
            history.rebuilt = False
            history.changed.clear()
            # Use a short consistent read, distinct from the allocation turn.
            db.execute('BEGIN')
            members = {}
            expired = []
            duplicates = 0
            for owner,key,pid,born,name,t,info in db.execute('SELECT * FROM feeds ORDER BY born,owner'):
                if not alive(pid,born):
                    expired.append((owner,t))
                    continue
                if not -10<=stamp-t<=STALE:
                    continue
                if key in members:
                    duplicates += 1
                    continue
                snapshot = json.loads(info)
                snapshot.update(as_of=t,local=owner==self.owner)
                members[key]=(name,snapshot,dict(db.execute('SELECT hour,games FROM hours WHERE owner=?',(owner,))))
            db.commit()
            if expired:
                db.execute('BEGIN IMMEDIATE')
                for owner,t in expired:
                    if db.execute('SELECT 1 FROM feeds WHERE owner=? AND stamp=?',(owner,t)).fetchone():
                        self.remove(db,owner)
                db.commit()
        result = summarize(sorted(members.values(),key=lambda r:r[0].casefold()),stamp,usage)
        result['duplicates'] = duplicates
        result['pending'] = sum(1 for row in result['rows'] if not row.get('ready', True))
        return result


class Production:
    def __init__(self, db, runner, pool):
        self.db, self.runner = db, runner
        self.exchange = Exchange(pool, db.store.workspace_identity)
        self.history = History()
        self.cpu = CpuUsage()
        self.stop = threading.Event()
        self.wake = asyncio.Event()
        self.latest = {'status':'loading'}
        self.task = None
        self.registered = False

    def start(self):
        self.task = asyncio.create_task(self.run())

    def snapshot(self):
        if self.latest.get('updated',time.time()) < time.time()-STALE:
            return {'status':'stale'}
        return self.latest

    def process(self, sample, live):
        stamp = time.time()
        rolling = self.history.update(sample,stamp,self.stop)
        _,_,_,rates,states,self.clocks = sample
        # Draining games still count when they finish. No replacement games
        # will start on a drained queue, so it cannot supply a sustained rate.
        playing = {tid for tid,_ in live if tid in rates}
        active = [rates[tid] for tid in playing]
        ready = all(v is not None and math.isfinite(v) for v in active)
        status = 'running' if playing else 'draining' if 'draining' in states else 'waiting' if rates else 'paused' if 'paused' in states else 'idle'
        body = dict(rolling,state=status,running=len(live),cpus=sum(c for _,c in live),
                    total=self.history.total,rate=sum(active) if ready else None)
        try:
            values = self.cpu.sample()
            usage = round(sum(values)/len(values),1) if values else None
        except (ValueError,RuntimeError,OSError):
            usage = None
        # Identify a single clock on generic folder names without publishing paths.
        self.exchange.name = self.exchange.label
        if len(self.clocks)==1:
            label = next(iter(self.clocks))
            if label and label not in self.exchange.name:
                self.exchange.name += ' · '+label
        return self.exchange.publish(self.history,body,time.time(),usage)

    async def run(self):
        loop = asyncio.get_running_loop()
        while not self.stop.is_set():
            try:
                if not self.registered:
                    # Register immediately, even while indexing a large workspace.
                    body = dict(ready=False, state='loading', running=0, cpus=0, total=0,
                                rate=None,last_hour=0,last_day=0,last_week=0)
                    await asyncio.to_thread(self.exchange.publish,self.history,body,time.time(),None)
                    self.registered = True
                active = [(g['tid'],g['resource_cost']['threads']) for g in self.runner.live.values()]
                sample = await loop.run_in_executor(self.db.executor,observe,self.db.store,self.history.reset)
                result = await asyncio.to_thread(self.process,sample,active)
                self.latest = dict(result,status='loading' if result['pending'] else 'ok')
            except Exception:
                if self.stop.is_set():
                    break
                if self.latest['status']!='unavailable':
                    LOG.warning('Combined production is unavailable. Retrying in background.',exc_info=True)
                self.latest = {'status':'unavailable'}
                self.history.reset = True
                self.registered = False
            try:
                await asyncio.wait_for(self.wake.wait(),INTERVAL)
            except asyncio.TimeoutError:
                pass

    async def close(self):
        self.stop.set()
        self.wake.set()
        if self.task:
            await self.task
        try:
            await asyncio.to_thread(self.exchange.close)
        except OSError:
            LOG.warning('Could not close the production cache.')
        except sqlite3.Error:
            LOG.warning('Production cache busy during shutdown.')

