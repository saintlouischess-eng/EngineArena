"""Tournament coverage by entry, separate from rating-pool eligibility.

Use one read transaction and one directional copy of each matchup. Working
memory is proportional to the number of entries plus the visible grid. No
per-game ledger, opening catalogue or engine paths are returned to the GUI.
"""
from collections import Counter
from contextlib import closing
import math
from statistics import median
import time

from .game_finder import connect,integer
from .rankings import order_sql
from .rr_priority import admission_rules
from .store import Store


class Components:
    def __init__(self,slots):
        self.parent={i:i for i in slots}
        self.size=dict.fromkeys(slots,1)

    def find(self,k):
        while k!=self.parent[k]:
            self.parent[k]=self.parent[self.parent[k]]
            k=self.parent[k]
        return k

    def join(self,a,b):
        i,j=self.find(a),self.find(b)
        if i==j:return
        if self.size[i]<self.size[j]:i,j=j,i
        self.parent[j]=i
        self.size[i]+=self.size.pop(j)


def _admissions(s,t,players):
    """Use the same active cohort and threshold as rr_priority.choose.

    A shortfall is the current distance to a moving target, not a schedule
    guarantee. The real dispatcher still checks availability and resources.
    """
    current=Counter()
    for w,b in s.db.execute("SELECT white,black FROM games WHERE tid=? AND invalid=0 AND state='running'",(t['id'],)):
        current[w]+=1
        current[b]+=1
    for slot,entry in players.items():
        entry['running']=current[slot]
    def count(slot):return players[slot]['games']+current[slot]
    for rule in admission_rules(s,t):
        previous=[i for i in rule['old_slots'] if i in players]
        average=sum(count(i) for i in previous)/len(previous) if previous else 0
        for i in rule['new_slots']:
            if i in players:
                players[i]['admission']=rule['mode']
                if rule['mode']=='catch_up':
                    players[i]['parity']=average
                    players[i]['shortfall']=max(0,math.ceil(average)-count(i))


def _coverage(s,t,n,offset):
    tid=t['id']
    settings=t['settings']
    paired=bool(settings['paired'])
    active=set(settings.get('rr_active_slots',range(t['slot_count'])))
    players={}
    # Absolute tournament points for choosing a small display range. This is
    # never labelled a bracket finishing position or an Elo ordering.
    for slot,name,w,d,l,pairs,points in s.db.execute("""
        SELECT r.slot,json_extract(p.profile,'$.name'),a.w,a.d,a.l,
               a.p0+a.p1+a.p2+a.p3+a.p4,r.score+r.bye_points
          FROM rankings r JOIN participants p ON p.slot=r.slot AND p.tid=r.tid
          JOIN aggregates a ON a.tid=r.tid AND a.a=r.slot AND a.b=-1
         WHERE r.tid=? ORDER BY """+order_sql(settings),(tid,)):
        if slot in active:
            players[slot]=dict(slot=slot,name=name,order=len(players)+1,points=points,
                games=w+d+l,wins=w,draws=d,losses=l,pairs=pairs if paired else None,
                opponents=0,completed_opponents=0,failures=0,historical=0,
                admission=None,parity=None,shortfall=0)
    _admissions(s,t,players)
    size=len(players)
    start=min(offset,max(0,((size-1)//n)*n))
    visible=list(players)[start:start+n]
    focus=set(visible)
    links=complete=group_links=group_complete=0
    matrix=[]
    graph=Components(players)
    for a,b,w,d,l,pairs in s.db.execute('''SELECT a,b,w,d,l,p0+p1+p2+p3+p4 FROM aggregates
          WHERE tid=? AND b>a AND w+d+l>0''',(tid,)):
        if a not in players or b not in players:continue
        links+=1
        players[a]['opponents']+=1
        players[b]['opponents']+=1
        met=not paired or pairs>0
        if met:
            complete+=1
            graph.join(a,b)
            players[a]['completed_opponents']+=1
            players[b]['completed_opponents']+=1
        if a in focus and b in focus:
            group_links+=1
            group_complete+=int(met)
            matrix.append([a,b,w,d,l,pairs if paired else None])
    for slot,item in players.items():item['group_size']=graph.size[graph.find(slot)]
    # Include historical faults for withdrawn engines, clearly marked. Only
    # official failures contribute to the fault rate of the current standings.
    problems=[]
    for slot,name,reason,attempts,official in s.db.execute('''
        SELECT f.slot,json_extract(p.profile,'$.name'),reason,attempts,official
          FROM engine_failures f JOIN participants p ON p.tid=f.tid AND p.slot=f.slot
         WHERE f.tid=? AND (attempts>0 OR official>0)
         ORDER BY official DESC,attempts DESC,f.slot,reason''',(tid,)):
        problems.append(dict(slot=slot,name=name,reason=reason,attempts=attempts,official=official,
                             withdrawn=slot not in players))
        if slot in players:
            players[slot]['failures']+=official
            players[slot]['historical']+=attempts
    games,invalid=s.db.execute("""SELECT coalesce(sum(CASE WHEN invalid=0 AND has_official=1 THEN n ELSE 0 END),0),
              coalesce(sum(CASE WHEN invalid=1 THEN n ELSE 0 END),0) FROM game_counts WHERE tid=?""",(tid,)).fetchone()
    pairs=None
    if paired:
        total=s.db.execute('SELECT coalesce(sum(p0+p1+p2+p3+p4),0) FROM aggregates WHERE tid=? AND b=-1',(tid,)).fetchone()[0]
        pairs=total//(1 if settings['format']=='self_play' else 2)
    matchups=size*(size-1)//2
    counts=[r['games'] for r in players.values()] or [0]
    qualified=[r['completed_opponents'] for r in players.values()] or [0]
    return dict(name=t['name'],format=settings['format'],state=t['state'],snapshot=time.time(),
        official=games,pairs=pairs,unmatched=games-2*pairs if paired else None,paired=paired,
        invalidated=invalid,active=size,retained=len(settings.get('rr_withdrawn_retained',[])),
        matchups=matchups,played_links=links,complete_links=complete,components=len(graph.size),
        largest_group=max(graph.size.values(),default=0),isolated=sum(1 for r in players.values() if not r['completed_opponents']),
        games_range=[min(counts),median(counts),max(counts)],opponents_range=[min(qualified),median(qualified),max(qualified)],
        catching_up=sum(1 for r in players.values() if r['shortfall']),entries=list(players.values()),
        matrix=dict(offset=start,limit=n,slots=visible,links=matrix,played=group_links,complete=group_complete),
        problems=problems,faults=sum(r['official'] for r in problems),
        fault_attempts=sum(r['attempts'] for r in problems))


def report(path,tid,q=None):
    options=q or {}
    n=integer(options.get('limit',16),2,32)
    offset=integer(options.get('offset',0))
    with closing(connect(path)) as db:
        s=Store.__new__(Store)
        s.db=db
        return _coverage(s,s.runtime_tournament(tid),n,offset)
