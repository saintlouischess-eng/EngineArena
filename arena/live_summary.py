"""Small dashboard facts computed from the same snapshot as the standings."""


def overview(store,t):
    tid=t['id']
    # Each decisive result increments the winner's wins AND, if relevant,
    # black_wins. Self-play records the White score in the shared slot instead.
    wins,black=store.db.execute('SELECT coalesce(sum(wins),0),coalesce(sum(black_wins),0) FROM rankings WHERE tid=?',(tid,)).fetchone()
    white=wins if t['settings']['format']=='self_play' else wins-black
    draws=t['official_games']-white-black
    if min(white,black,draws)<0:
        # Inconsistent historical counters are not data for a chart.
        t['outcomes']=None
    else:
        t['outcomes']={'white':white,'draws':draws,'black':black}
    t['featured_game']=None
    converted=bool(store.db.execute("SELECT 1 FROM preferences WHERE name='archive_converted_v1'").fetchone())
    t['recording']=t['settings'].get('recording_mode','archive' if converted else 'classic')
    if t['state']=='paused' and not t['official_games'] and t.get('opening_count')==1:
        # Do not invent a starting diagram for a custom opening or Chess960.
        row=store.db.execute("SELECT json_extract(settings,'$.openings[0].fen') FROM tournaments WHERE id=?",(tid,)).fetchone()
        if row:t['initial_fen']=row[0]
    if t['state'] not in ('paused','completed') or not t['official_games']:
        return
    # Highest completed game number, NOT necessarily the last one to finish.
    # Scheduling and completion order may differ, particularly during catch-up.
    row=store.one("""SELECT g.id,g.number,g.white,g.black,g.official,a.result,a.reason,
                    json_extract(g.opening,'$.fen') fen
               FROM games g CROSS JOIN attempts a ON a.id=g.official
               WHERE g.tid=? AND g.state='completed' AND g.invalid=0
               ORDER BY g.number DESC LIMIT 1""",(tid,))
    if row:
        for side in ('white','black'):
            r=store.db.execute("SELECT json_extract(profile,'$.name') FROM participants WHERE tid=? AND slot=?",
                               (tid,row[side])).fetchone()
            row[side]=r[0] if r and r[0] else '—'
        t['featured_game']=row
