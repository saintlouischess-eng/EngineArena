from .i18n import t as _t,h as _h,number as _number
"""Bounded-memory search summaries from a committed report snapshot.

Read each selected official attempt's moves once, including both engine sides.
Never infer historical hardware or attribute system-wide sensors to a process.
"""
from dataclasses import asdict
import json

from .knockout import game_control
from .models import TimeControl
from .report_evidence import FAILURES, filename

# Installed only in the isolated report worker. Ordinary callers remain pure.
progress = lambda done, total: None


METRICS = (
    ('elapsed', 'Measured thinking time (s)', 4),
    ('time', 'Engine-reported search time (s)', 4),
    ('depth', 'Depth (plies)', 2),
    ('seldepth', 'Selective depth (plies)', 2),
    ('nodes', 'Reported search nodes', 0),
    ('nps', 'Engine-reported NPS', 0),
    ('hashfull', 'Reported hash occupancy (%)', 2),
    ('tbhits', 'Reported tablebase hits', 0),
    ('remaining', 'Clock after move (s)', 4),
)


def collect(view,tid,settings,displayed,sessions):
    from .game_archive import RecordStreams
    with RecordStreams(view.db) as streams:
        return _collect(view,tid,settings,displayed,sessions,streams)


def _collect(view,tid,settings,displayed,sessions,streams):
    from .move_metrics import observe,merge
    from .game_archive import find
    from functools import lru_cache
    profiles = {x['rank']['slot']: x['profile'] for x in displayed}
    output = {slot: [] for slot in profiles}
    if not profiles:
        return output
    tables = {r['name'] for r in view.rows("SELECT name FROM sqlite_master WHERE type='table'")}
    linked = {'run_attempts', 'attempt_engines', 'engine_evidence'} <= tables
    fields = 'ra.sid,xw.evidence white_evidence,xb.evidence black_evidence' if linked else 'NULL sid,NULL white_evidence,NULL black_evidence'
    joins = '''LEFT JOIN run_attempts ra ON ra.aid=a.id
        LEFT JOIN attempt_engines xw ON xw.aid=a.id AND xw.side='white'
        LEFT JOIN attempt_engines xb ON xb.aid=a.id AND xb.side='black' ''' if linked else ''

    @lru_cache(maxsize=256)
    def evidence(key):
        if key is None:return '{}'
        row=view.one('SELECT body FROM engine_evidence WHERE id=?',(key,))
        return row['body'] if row else '{}'

    # Controls do not change inside a profile's ordinary games. A playoff can
    # override this clock, and must stay in an independent measurement group.
    def standard(profile):
        control=asdict(TimeControl.parse(game_control(settings,profile,{})))
        return control,json.dumps(control,sort_keys=True)
    defaults={slot:standard(profile) for slot,profile in profiles.items()}
    query = '''SELECT g.white,g.black,g.opening,a.id aid,a.result,a.reason,'''+fields+'''
        FROM games g JOIN attempts a ON a.id=g.official '''+joins+'''
        WHERE g.tid=? AND g.invalid=0 AND g.official IS NOT NULL AND
        (g.white IN (SELECT value FROM json_each(?)) OR g.black IN (SELECT value FROM json_each(?)))
        ORDER BY g.number'''
    slots = json.dumps(list(profiles))
    grouped = {}
    session_map = {s['id']: i for i, s in enumerate(sessions, 1)}
    # The first-50 option can touch a small fraction of the event. Count a
    # game between two displayed engines once, just like the loop below.
    if len(profiles) < view.one('SELECT count(*) n FROM participants WHERE tid=?',(tid,))['n']:
        total=view.one('''SELECT count(*) n FROM games WHERE tid=? AND invalid=0 AND official IS NOT NULL AND
            (white IN (SELECT value FROM json_each(?)) OR black IN (SELECT value FROM json_each(?)))''',
            (tid,slots,slots))['n']
    else:
        total=view.one('SELECT coalesce(sum(n),0) n FROM game_counts WHERE tid=? AND invalid=0 AND has_official=1',(tid,))['n']
    done=0
    progress(done,total)
    for row in view.db.execute(query, (tid, slots, slots)):
        opening = json.loads(row['opening'])
        first_white = opening['fen'].split()[1] == 'w'
        sides = {}
        for side in ('white', 'black'):
            slot = row[side]
            if slot not in profiles:
                continue
            if opening.get('playoff_time_control'):
                control=asdict(TimeControl.parse(game_control(settings,profiles[slot],opening)))
                identifier=json.dumps(control,sort_keys=True)
            else:
                control,identifier=defaults[slot]
            phase = 'Tiebreaks' if opening.get('competition_stage') == 'playoff' else 'Regular games'
            observation=evidence(row[side+'_evidence'])
            key=(slot,row['sid'],phase,identifier,observation)
            if key not in grouped:
                b = {'control': control, 'clocked': TimeControl.parse(control).clocked, 'phase': phase, 'session': session_map.get(row['sid']),
                     'observation': json.loads(observation), 'games': 0, 'white': 0, 'black': 0,
                     'wins': 0, 'draws': 0, 'losses': 0, 'moves': 0, 'metrics': {},
                     'failures': {}, 'timed_nodes': 0, 'timed_seconds': 0, 'timed_moves': 0,
                     'reported_nodes': 0, 'reported_seconds': 0, 'reported_moves': 0,
                     'low_clock': 0, 'negative_clock': 0, 'cp_moves': 0, 'mate_moves': 0,
                     'wdl_moves': 0, 'invalid_values': 0}
                grouped[key] = b
                output[slot].append(b)
            b = sides[side] = grouped[key]
            b['games'] += 1
            b[side] += 1
            won = row['result'] == ('1-0' if side == 'white' else '0-1')
            lost = row['result'] == ('0-1' if side == 'white' else '1-0')
            b['wins' if won else 'losses' if lost else 'draws'] += 1
            if lost and row['reason'] in FAILURES:
                b['failures'][row['reason']] = b['failures'].get(row['reason'], 0) + 1
        record=find(view.db,row['aid'],streams) if 'game_records' in tables else None
        summary=record.measurements(first_white,streams) if record else None
        if summary is not None:
            for side,b in sides.items():
                merge(b,summary[side])
        else:
            if record:
                rows=record.moves(streams)
            else:
                from .game_archive import move_source
                rows=move_source(view.db,row['aid'])
            for ply,uci,san,fen,elapsed,clocks,info in rows:
                side='white' if (ply%2==1)==first_white else 'black'
                if side in sides:
                    observe(sides[side],side,elapsed,info,clocks)
        done+=1
        if done%128==0:progress(done,total)
    progress(done,done)
    return output


def formatted(value, digits=2):
    return _number(value,digits) if value is not None else _t('Not reported')


def section(groups, evidence, esc, table, time_description):
    body = _h('<section data-report-technical><h4>Engine technical readout</h4>')
    if not groups:
        return body+_h('<p>No completed official games for this engine yet.</p></section>')
    for index, b in enumerate(groups, 1):
        sid = b['session']
        session = evidence['sessions'][sid-1] if sid else None
        data = session['body'] if session else {}
        hardware = data.get('hardware', {})
        resources = data.get('resources', {})
        observation = b['observation']
        rows = [(_t('Time control'), time_description(b['control'])),
                (_t('Hardware session'), _t('Run session {0}' ,f'{sid}') if sid else _t('Not recorded; current hardware is not substituted')),
                *([(_t('Engine process'), _t('Reused process') if observation['process_reused'] else _t('New process'))]
                  if isinstance(observation.get('process_reused'), bool) else []),
                ('CPU', hardware.get('cpu', _t('Not recorded'))),
                (_t('Physical cores / logical processors'), f"{hardware.get('physical_cores', 'N/A')} / {hardware.get('logical_processors', 'N/A')}"),
                (_t('Installed RAM (GiB)'), formatted(hardware.get('ram_gib'), 1)),
                (_t('Session CPU thread budget'), resources.get('cpu_threads', _t('Not recorded'))),
                (_t('Initial session game limit'), resources.get('game_limit', _t('Not recorded'))),
                (_t('GPU reported by engine'), observation.get('gpu', _t('Not identified'))),
                (_t('Engine configuration'), _t('Observed settings shown below') if observation.get('options') else _t('No per-attempt options recorded; saved profile above')),
                (_t('Game appearances (White / Black)'), f"{b['games']:,} ({b['white']:,} / {b['black']:,})"),
                (_t('W-D-L in this group'), f"{b['wins']}–{b['draws']}–{b['losses']}"),
                (_t('Legal engine moves sampled'), f"{b['moves']:,}"),
                (_t('Profile book moves (excluded from search metrics)'),b.get('book_moves',0)),
                (_t('Engine-attributed forfeits'), '; '.join(f'{k.replace("_", " ")}: {v}' for k, v in sorted(b['failures'].items())) or _t('None'))]
        for key in ('Threads', 'Hash', 'MultiPV', 'NNCacheSize'):
            value = next((v for k, v in observation.get('options', {}).items() if k.casefold() == key.casefold()), None)
            if value is not None:
                rows.append((_t('Observed ')+key+(_t(' (MB)') if key == 'Hash' else _t(' (positions)') if key == 'NNCacheSize' else ''), value))
        for key, label in (('network_file', _t('Loaded network')), ('backend', _t('Backend'))):
            if observation.get(key):
                rows.append((label, filename(observation[key]) if key == 'network_file' else observation[key]))
        if observation.get('network', {}).get('sha256'):
            rows.append((_t('Network SHA-256'), observation['network']['sha256']))
        body += _h('<h5>')+esc(_t('Readout {0} · {1}' ,f'{index}',f"{_t(b['phase'])}"))+'</h5>'+table([_t('Readout condition'), _t('Value')], rows)
        metric_rows = []
        for key, name, digits in METRICS:
            m = b['metrics'].get(key)
            metric_rows.append((_t(name), f"{m['count'] if m else 0:,} / {b['moves']:,}",
                                *([formatted(m['sum']/m['count'], digits), formatted(m['min'], digits), formatted(m['max'], digits)] if m else [_t('Not reported')]*3)))
        body += table([_t('Search measurement'), _t('Moves with data'), _t('Average'), _t('Minimum'), _t('Maximum')], metric_rows)
        totals = [(_t('Measured thinking time, summed (s)'), formatted(b['metrics'].get('elapsed', {}).get('sum'), 4)),
                  (_t('Reported search nodes, summed'), formatted(b['metrics'].get('nodes', {}).get('sum'), 0)),
                  (_t('Nodes / measured search second'), formatted(b['timed_nodes']/b['timed_seconds'], 0) if b['timed_seconds'] else _t('Unavailable')),
                  (_t('Moves in measured-rate calculation'), f"{b['timed_moves']:,} / {b['moves']:,}"),
                  (_t('Nodes / engine-reported second'), formatted(b['reported_nodes']/b['reported_seconds'], 0) if b['reported_seconds'] else _t('Unavailable')),
                  (_t('Moves in reported-rate calculation'), f"{b['reported_moves']:,} / {b['moves']:,}"),
                  (_t('Clock at or below 1 s after move'), b['low_clock'] if b['metrics'].get('remaining') else _t('No clock readings')),
                  (_t('Negative clock after move'), b['negative_clock'] if b['metrics'].get('remaining') else _t('No clock readings')),
                  (_t('Evaluation coverage (cp / mate / WDL)'), _t('{0} / {1} / {2} moves' ,f"{b['cp_moves']:,}",f"{b['mate_moves']:,}",f"{b['wdl_moves']:,}"))]
        if b['invalid_values']:
            totals.append((_t('Malformed metric values excluded'), b['invalid_values']))
        body += table([_t('Search summary'), _t('Value')], totals)
    return body+'</section>'
