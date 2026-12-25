"""Read-only tournament checks. Only the allowlisted 'support' object may be exported."""
import datetime
import json
import os
from pathlib import Path
import shutil
import sqlite3

import psutil

from . import __version__
from .opening_controls import mode, blocked, REASONS
from .opening_history import PREFIX
from .reliability import REASONS as ENGINE_FAULTS
from .resources import fits, game_cost
from .space_reserve import GIB, STOP_NOTE, UNKNOWN_NOTE
from .standings import read_committed
from .rating_center import control
from .models import FORMATS


def quick_check(path):
    def check(view):
        return view.db.execute('PRAGMA quick_check(1)').fetchone()[0]=='ok'
    try:return read_committed(path,check)
    except (OSError,sqlite3.Error):return False


def support_clock(value):
    tc=control(value)
    if tc['kind']=='staged':
        tc['stages']=[{k:s.get(k,0) for k in ('moves','seconds','increment')} for s in tc['stages']]
    return tc


def disk(folder, reserve):
    try:free=shutil.disk_usage(folder).free
    except OSError:free=None
    return {'free_gib':round(free/GIB,2) if free is not None else None,
            'reserve_gib':reserve,'low':free is None or free<reserve*GIB}


def inspect_files(profiles):
    from .fingerprints import verify
    faults=[];checked=0;unverified=0
    for slot,p in profiles.items():
        try:
            path=Path(p['path'])
            if not path.is_file():raise FileNotFoundError
            if p.get('cwd') and not Path(p['cwd']).is_dir():raise FileNotFoundError
            verify(p)
            if p.get('fingerprints') or p.get('sha256'):checked+=1
            else:unverified+=1
        except (OSError,KeyError,TypeError,RuntimeError):
            faults.append((slot,'missing or unreadable'))
        except ValueError:
            faults.append((slot,'fingerprint changed'))
    return dict(checked=checked,unverified=unverified,faults=len(faults)),[
        {'name':profiles[i].get('name','Engine'),'issue':why} for i,why in faults[:20]]


def _read(view,tid,offset=0):
    t=view.runtime_tournament(tid)
    s=t['settings']
    active=set(s.get('rr_active_slots',range(t['slot_count'])))
    profiles={slot:json.loads(raw) for slot,raw in view.db.execute(
        'SELECT slot,profile FROM participants WHERE tid=? ORDER BY slot',(tid,)) if slot in active}
    hold=blocked(view,t)
    counts=view.rows('SELECT state,has_official,sum(n) n FROM game_counts WHERE tid=? AND invalid=0 GROUP BY 1,2',(tid,))
    failures=view.rows('SELECT slot,reason,attempts,official FROM engine_failures WHERE tid=? AND attempts>0 ORDER BY attempts DESC,slot',(tid,))
    decisions=view.one("""SELECT count(*) n,count(owner) used FROM opening_exceptions WHERE tid=?""",(tid,))
    spares=view.one('SELECT count(*) n FROM opening_spares WHERE tid=?',(tid,))['n']
    pending=view.rows("""SELECT white,black,number FROM games WHERE tid=? AND state='pending'
                     AND invalid=0 ORDER BY schedule_index,number LIMIT 64""",(tid,))
    incomplete=view.one('SELECT count(*) n FROM opening_gaps')['n']
    reviews=view.rows("""SELECT r.aid,r.body,r.ended,g.id,g.number,g.white,g.black,a.reason
        FROM delay_reviews r JOIN attempts a ON a.id=r.aid JOIN games g ON g.id=a.gid
        WHERE r.tid=? AND g.invalid=0 AND g.official=r.aid
        ORDER BY r.failed DESC,r.ended DESC,r.rowid DESC LIMIT 101 OFFSET ?""",(tid,offset))
    for entry in reviews:entry['evidence']=json.loads(entry.pop('body'))
    return t,profiles,hold,counts,failures,decisions,spares,pending,incomplete,reviews


def diagnose(path,tid,runtime,deep=False):
    # End the read transaction before touching potentially slow engine drives.
    offset=max(0,min(100000000,int(runtime.get('review_offset',0))))
    t,profiles,hold,counts,failures,decisions,spares,pending,gaps,reviews=read_committed(path,_read,tid,offset)
    s=t['settings'];policy=mode(s)
    checked=disk(Path(path).parent,runtime['reserve'])
    memory=runtime.get('memory') or s.get('memory_budget_mb') or int(psutil.virtual_memory().available/2**20*.85)
    limits={**s,'memory_budget_mb':memory}
    budget=s.get('cpu_budget') or os.cpu_count() or 1
    def name(slot):return profiles.get(slot,{}).get('name','Engine')
    for entry in reviews:
        for side in ('white','black'):entry[side]=name(entry[side])
    def running(state):return sum(r['n'] for r in counts if r['state']==state)
    running_count=running('running')
    official=sum(r['n'] for r in counts if r['has_official'])
    reason=hold['reason'] if hold else 'legacy' if t['note'].startswith(PREFIX) else None
    pair=None
    if hold:
        pair=dict(number=hold['number']+1,pair=hold['pair']+1,players=[name(i) for i in hold['slots']],
                  fen=hold['fen'],started=hold['started'],ticket=hold['ticket'],
                  clocks=hold.get('clocks',[s['time_control']]*2))
    # Check materialized pending games against an otherwise idle budget. The live
    # scheduler remains authoritative for concurrency, events and shared resources.
    rejected=[]
    for g in pending:
        if g['white'] not in profiles or g['black'] not in profiles:continue
        cost=game_cost(profiles[g['white']],profiles[g['black']],s['ponder'])
        ok,why=fits(cost,dict(threads=0,memory_mb=0,gpu={}),limits)
        if not ok:rejected.append(dict(game=g['number']+1,why=why))
    problems={k:sum(r['attempts']for r in failures if r['reason']==k) for k in ENGINE_FAULTS}
    issues=[dict(name=name(r['slot']),reason=r['reason'],attempts=r['attempts'],official=r['official'])
            for r in failures[:12]]
    integrity=None;files=None;file_list=[]
    if deep:
        integrity=quick_check(path)
        files,file_list=inspect_files(profiles)
    queue=t.get('queue')or{}
    state=t['state']
    severity='normal'
    if runtime.get('failure') or integrity is False:
        code='storage';why='Saving or database checks failed'
        fix='Use Worker & recovery to verify files and resolve the storage error before resuming.'
    elif checked['low'] or t['note'] in (STOP_NOTE,UNKNOWN_NOTE):
        code='space';why='Workspace drive or free-space reserve'
        fix='Check drive access and the free-space reserve under Worker & recovery. Resume after resolving it.'
    elif t['dependency']:
        code='dependency';why='A dependent result or stage needs attention'
        fix='Review the tournament or event dependency before resuming.'
    elif runtime.get('error') or runtime.get('maintenance'):
        code='worker';why='Worker needs attention'
        fix='Check Worker & recovery. Let maintenance finish and resolve any error before resuming.'
    elif reason:
        code=reason
        why,fix={
            'legacy':('Opening history stopped play','Resume once to identify the pairing in 2.0.7. If this happens again, check the warning and the pairing.'),
            'missing':('Earlier results have no recorded opening','Restore verified evidence under New tournament → Opening history. An exception permits an unchecked position without repairing the missing history.'),
            'fixed':('This position has already been used','The standard start counts as one position. Supply fresh openings or explicitly allow this repeat.'),
            'repeat':('Review a repeated position','Strict mode will try another unused position. Choose a one-time exception to play the proposed repeat instead.'),
            'started':('A started pair overlaps an older game','The recorded position must stay the same. Review both games before allowing a repeat.'),
            'exhausted':('No unused opening remains for this matchup','Supply additional positions for this tournament, or allow a repeat if this test calls for one.')
        }[reason]
    elif t['note'].startswith('No remaining game fits') or (not running_count and pending and len(rejected)==len(pending)):
        code='budget';why='Review game resource limits'
        fix='Check the CPU, memory and GPU budgets against the engine settings. Lower concurrency can free resources for other games.'
    elif state!='completed' and (runtime.get('waiting') not in (None,'','Running','Tournament game limit reached')
            or queue.get('held') or (queue and queue.get('mode')=='paused' and state=='paused')):
        code='queue';why='Check scheduling in Tournament manager'
        fix='Check the hold, queue order and available resources. Resume the queue if this tournament is queued.'
    elif state=='draining':
        code='draining';why='Finishing games';fix='Wait until all active games and pending writes finish.'
    elif state=='paused':
        code='paused';why='Tournament paused';fix='Review the saved message, then use Start / resume when ready.'
    elif state=='completed':
        code='completed';why='Tournament completed';fix='Review the results and exports.'
    else:
        code='running';why='Tournament running';fix='Check the current board count and any engine failures below.'
    if code in ('storage','space','dependency','worker'):severity='critical'
    elif reason or code in ('budget','queue') or failures or (files and files['faults']):severity='attention'
    # Never include arbitrary strings, names, paths, FEN, command lines, raw errors,
    # fingerprints, IDs or machine identifiers in a file destined for support.
    support=dict(version=__version__,checked_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
        format=s['format'] if s['format'] in FORMATS else 'other',clock=support_clock(s['time_control']),
        blocked_game=pair['number'] if pair else None,blocked_clocks=[support_clock(c) for c in pair['clocks']] if pair else [],
        state=state if state in ('running','paused','completed','draining') else 'other',
        code=code,severity=severity,participants=len(profiles),scheduled=int(t['total']),official=official,
        paired=bool(s.get('paired')),active_games=running_count,concurrency=int(s['concurrency']),
        protection=policy,opening_count=t['opening_count'],supplement_count=spares,
        opening_problem=reason if reason in (*REASONS,'legacy') else None,missing_records_in_workspace=gaps,
        exceptions_used=decisions['used'],exceptions_pending=decisions['n']-decisions['used'],
        failure_attempts=problems,official_failures=sum(r['official'] for r in failures),
        database_quick_check=integrity,engine_files=files,storage=checked,
        cpu_budget=int(budget),memory_budget_mb=int(memory),available_mb=int(psutil.virtual_memory().available/2**20),
        pending_games_sampled=len(pending),over_budget=len(rejected),queue_hold=bool(queue.get('held')),
        dependency=bool(t['dependency']),saving_failed=bool(runtime.get('failure')),
        saving_pending=int(runtime.get('pending',0)),worker_error=bool(runtime.get('error')))
    return dict(support=support,headline=why,advice=fix,detail=runtime.get('failure') or runtime.get('error') or t['dependency'] or t['note'] or runtime.get('waiting') or '',
                pair=pair,revision=t['setup_revision'],failures=issues,file_issues=file_list,
                delay_reviews=reviews[:100],review_offset=offset,more_reviews=len(reviews)>100,probes=runtime.get('probes','unavailable'),
                conflicts=rejected[:5],can_change=state=='paused' and not running_count and severity!='critical'
                and not runtime.get('pending'),depth=(s.get('opening_source') or {}).get('depth',16),
                managed=bool(t.get('event') or (queue and not queue.get('finished'))))
