"""Tournament throughput, sampled by the worker, never by a display poll.

A clock per tournament counts observed active seconds. Each checkpoint records
the number of new official games, independent of the current schedule size.
All reads use the same transaction as the standings. No game history scan.
"""
import time

WINDOWS = (600, 3600, 10800, 86400)


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS pace_clock(
      tid TEXT PRIMARY KEY, session TEXT, stamp REAL, running INTEGER,
      official INTEGER, slots INTEGER, budget INTEGER, elapsed REAL,
      scored INTEGER, since REAL, baseline INTEGER
    ) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS pace_samples(
      tid TEXT, elapsed REAL, scored INTEGER,
      PRIMARY KEY(tid,elapsed)
    ) WITHOUT ROWID;
    """)


def sample(store, tid, session, stamp, active):
    db = store.db
    prev = store.one('SELECT * FROM pace_clock WHERE tid=?', (tid,))
    if not active and (not prev or not prev['running']):
        return
    limits = db.execute("""SELECT json_extract(body,'$.concurrency'),
                       coalesce(json_extract(body,'$.cpu_budget'),0)
                       FROM run_settings WHERE tid=?""", (tid,)).fetchone()
    if not limits:
        return
    slots, budget = limits
    done = db.execute("""SELECT coalesce(sum(n),0) FROM game_counts
                         WHERE tid=? AND invalid=0 AND has_official=1""", (tid,)).fetchone()[0]
    elapsed = scored = since = baseline = 0
    if prev:
        elapsed, scored = prev['elapsed'], prev['scored']
        since, baseline = prev['since'], prev['baseline']
        delta = stamp - prev['stamp']
        if (slots, budget) != (prev['slots'], prev['budget']):
            # Keep actual historical rates but base the forecast only on the
            # new capacity. Never extrapolate a linear speedup from core count.
            since, baseline = elapsed, scored
        elif prev['running'] and session == prev['session'] and 0 < delta <= 60:
            elapsed += delta
            scored += max(0, done - prev['official'])
            db.execute('INSERT INTO pace_samples VALUES (?,?,?)', (tid, elapsed, scored))
            # Keep the predecessor of the widest boundary, too.
            db.execute("""DELETE FROM pace_samples WHERE tid=? AND elapsed <
                          (SELECT max(elapsed) FROM pace_samples WHERE tid=? AND elapsed<=?)""",
                       (tid,tid,elapsed-WINDOWS[-1]))
    db.execute('INSERT OR REPLACE INTO pace_clock VALUES(?,?,?,?,?,?,?,?,?,?,?)',
               (tid, session, stamp, int(active), done, slots, budget, elapsed, scored, since, baseline))


def history(store, tournament):
    tid = tournament['id']
    clock = store.one('SELECT * FROM pace_clock WHERE tid=?', (tid,))
    if not clock:
        return {}
    end, count = clock['elapsed'], clock['scored']
    settings = tournament['settings']
    same = (clock['slots'],clock['budget']) == (settings.get('concurrency'),settings.get('cpu_budget',0))
    windows = {}
    for width in WINDOWS:
        start = store.one("""SELECT elapsed,scored FROM pace_samples
                             WHERE tid=? AND elapsed<=? ORDER BY elapsed DESC LIMIT 1""",
                          (tid,end-width)) if end >= width else None
        elapsed = end - (start['elapsed'] if start else 0)
        games = count - (start['scored'] if start else 0)
        windows[str(width)] = measurement(elapsed, games)
    primary = windows['10800']
    if end-clock['since'] < primary['seconds']:
        primary = measurement(end-clock['since'], count-clock['baseline'])
    return dict(windows=windows, forecast=primary if same else measurement(0,0),
                sampled_at=clock['stamp'], active=bool(clock['running']), same_limits=same)


def measurement(seconds, games):
    return dict(seconds=seconds, games=games, rate=games*3600/seconds if seconds>0 else None)


def estimate(result, history, active, now=None):
    result['pace'] = history
    if not history:
        if not active:
            result['status']='waiting'
        return result
    now = time.time() if now is None else now
    # Brief gaps between dispatches must not flicker the display.
    if not active and not 0 <= now-history['sampled_at'] <= (60 if history['active'] else 12):
        return result | {'status':'waiting'}
    basis = history['forecast']
    if basis['seconds'] < 10 or basis['games'] < 2:
        return result
    rate = basis['rate']
    eta = result['remaining_games'] * 3600 / rate
    return result | dict(eta_seconds=eta, games_per_hour=rate, status='estimated',
                         finish_at=now+eta, daily_games=rate*24,
                         basis='Up to three active hours at current tournament limits.')
