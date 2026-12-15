"""Opening/color reports from a consistent read-only WAL snapshot.

Queries run outside the tournament writer. Only current official attempts count;
replacement, diagnostic replay and round invalidation need no copied game data.
"""
import csv
import io
import json
from pathlib import Path
import sqlite3
from .stats import summarize


def crosstable(path,tid,row=0,column=0,search='',confidence=95):
    if row<0 or column<0:raise ValueError('Invalid crosstable page')
    db=sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True,timeout=30);db.row_factory=sqlite3.Row
    try:
        db.execute('BEGIN')
        from .run_settings import settings_row
        tournament=settings_row(db,tid)
        if not tournament:raise ValueError('Tournament not found')
        settings=json.loads(tournament['settings']);where="FROM participants WHERE tid=? AND json_extract(profile,'$.name') LIKE ? AND slot IN (SELECT slot FROM rankings WHERE tid=participants.tid)";args=(tid,'%'+search+'%')
        total=db.execute('SELECT count(*) '+where,args).fetchone()[0]
        def page(offset):return [dict(r) for r in db.execute("SELECT slot,json_extract(profile,'$.name') name "+where+' ORDER BY slot LIMIT 20 OFFSET ?',(*args,offset))]
        rows=page(row);columns=page(column);cells=[]
        if rows and columns:
            sql='SELECT * FROM aggregates WHERE tid=? AND a IN ('+','.join('?' for _ in rows)+') AND b IN ('+','.join('?' for _ in columns)+') AND w+d+l>0'
            for r in db.execute(sql,(tid,*(p['slot'] for p in rows),*(p['slot'] for p in columns))):
                values=summarize(r['w'],r['d'],r['l'],[r[f'p{i}'] for i in range(5)] if settings['paired'] else None,confidence)
                if r['a']==r['b']:values.update(elo=None,ci=None,ci_conservative=None,ci95=None,ci95_conservative=None,los=None,model='Self-play, White perspective; no between-engine inference')
                cells.append({'a':r['a'],'b':r['b'],**values})
        from .knockout import sample_note
        return {'total':total,'rows':rows,'columns':columns,'cells':cells,'paired':settings['paired'],'sample_scope':sample_note(settings)}
    finally:db.close()


def counts(w,d,l):
    n=w+d+l
    return {'games':n,'wins':w,'draws':d,'losses':l,'score_pct':100*(w+d/2)/n if n else None,'draw_pct':100*d/n if n else None}


def _opening_groups(db, tid, slot):
    """Count each official result once, grouping pairs before openings.

    A player filter can use the two partial finder indexes. A self-play game
    belongs to the White branch only. Group on small keys rather than spooling
    the name and FEN of every individual game into SQLite's temporary tables.
    """
    source = """
        SELECT g.pair_no, coalesce(json_extract(g.opening, '$.selection'), 0) AS idx,
               g.number, a.result, {color} AS as_white
        FROM games g JOIN attempts a ON a.id=g.official
        WHERE g.tid=:tid AND g.invalid=0 AND g.official IS NOT NULL
          AND a.result IN ('1-0','0-1','1/2-1/2')"""
    games = source.format(color=1)
    if slot >= 0:
        games += " AND g.white=:slot UNION ALL " + source.format(color=0)
        games += " AND g.black=:slot AND g.white<>:slot"
    # The leg grouping is independent of play order, so interrupted pairs,
    # catch-up scheduling and replacements are handled in the same snapshot.
    sql = f"""
        WITH scored AS ({games}),
        pairs AS (
            SELECT pair_no, idx, min(number) AS first_no, count(*) AS legs,
                   sum(as_white AND result='1-0') AS ww,
                   sum(as_white AND result='1/2-1/2') AS wd,
                   sum(as_white AND result='0-1') AS wl,
                   sum(NOT as_white AND result='0-1') AS bw,
                   sum(NOT as_white AND result='1/2-1/2') AS bd,
                   sum(NOT as_white AND result='1-0') AS bl
            FROM scored GROUP BY pair_no, idx
        )
        SELECT idx, min(first_no), sum(legs=2),
               sum(ww), sum(wd), sum(wl), sum(bw), sum(bd), sum(bl)
        FROM pairs GROUP BY idx ORDER BY idx"""
    return db.execute(sql, {'tid': tid, 'slot': slot})


def opening_csv(report):
    context = {'sample_scope': report['sample_scope']} if report.get('sample_scope') else {}
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=[
        'perspective', 'opening_index', 'name', 'fen', 'games', 'wins',
        'draws', 'losses', 'score_pct', 'draw_pct', 'complete_pairs', *context])
    writer.writeheader()
    for row in report['openings']:
        writer.writerow({'perspective': report['perspective'], **row, **context})
    return output.getvalue()


def opening_report(path, tid, slot=-1, offset=0, limit=50, export=False):
    from .knockout import sample_note
    from .run_settings import settings_row

    if slot < -1 or offset < 0 or limit < 1:
        raise ValueError('Invalid report page or participant')
    db = sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA cache_size=-16384')
        db.execute('PRAGMA temp_store=FILE')
        db.execute('BEGIN')
        tournament = settings_row(db, tid)
        if not tournament:
            raise ValueError('Tournament not found')
        settings = json.loads(tournament['settings'])
        profile = None
        if slot >= 0:
            p = db.execute('SELECT profile FROM participants WHERE tid=? AND slot=?', (tid, slot)).fetchone()
            if not p:
                raise ValueError('Participant not found')
            profile = json.loads(p[0])['name']
        revision = db.execute('SELECT revision FROM report_revisions WHERE tid=?', (tid,)).fetchone()
        note = sample_note(settings)
        base = {
            'tournament': tid, 'name': tournament['name'], 'slot': slot, 'profile': profile,
            'perspective': profile or 'White side across the tournament', 'revision': revision[0] if revision else 0,
            'offset': offset, 'paired': settings['paired'],
            'model': 'Descriptive official results. Color subsets are not independent opening pairs. No rating inference is made.'}
        if note:
            base['model'] += ' ' + note
            base['sample_scope'] = note

        total = 0
        by_color = [0] * 6

        def rows():
            nonlocal total
            for idx, first, pairs, *scores in _opening_groups(db, tid, slot):
                total += 1
                for k, n in enumerate(scores):
                    by_color[k] += n
                if not export and not offset < total <= offset + limit:
                    continue
                # A unique (tid, number) lookup only for the visible openings.
                raw = db.execute('SELECT opening FROM games WHERE tid=? AND number=?', (tid, first)).fetchone()[0]
                opening = json.loads(raw)
                yield {'opening_index': idx, 'name': opening.get('name') or 'Opening', 'fen': opening.get('fen'),
                       **counts(*(scores[i] + scores[i+3] for i in range(3))),
                       'complete_pairs': pairs if settings['paired'] else None}

        if export is True or export == 'csv':
            return opening_csv({**base, 'openings': rows()})
        page = list(rows())
        colors = [{'color': color, **counts(*values)}
                  for color, values in (('White', by_color[:3]), ('Black', by_color[3:])) if sum(values)]
        summary = counts(*(by_color[i] + by_color[i+3] for i in range(3)))
        return {**base, 'total_openings': total, 'openings': page, 'summary': summary, 'colors': colors}
    finally:
        db.close()
