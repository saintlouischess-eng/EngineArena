"""Read each attempt once for the standard, non-technical report.

All consumers share the same WAL snapshot. Sort starts in SQLite, where the
sorter may spill, then keep just overlapping game ends in a heap. Do not retain
one Python timestamp / game object for every game in a long tournament.
"""
from collections import Counter,defaultdict
from heapq import heappush,heappop
from time import time

# Optional observer installed only inside a cancellable report process.
progress = None


class Ledger:
    def __init__(self,view,tid,selected):
        selected=set(selected)
        self.clock=time()
        self.tid=tid
        results=Counter()
        reasons=Counter()
        modes=Counter()
        colors=defaultdict(lambda:{'white':[0,0,0],'black':[0,0,0]})
        matrix=Counter() if len(selected)<=20 else None
        started_at=ended_at=None
        peak=0
        total=official=running=interrupted=archived=0
        ends=[]
        outcomes={'1-0':0,'1/2-1/2':1,'0-1':2}
        if progress:
            target=view.one('''SELECT coalesce(sum(n),0) n FROM game_counts
                WHERE tid=? AND invalid=0 AND has_official=1''',(tid,))['n']
            progress(0,target)
        # Small, explicit projection. Sorting the full attempts table (with
        # clocks, machine identities, etc.) would multiply temporary space.
        rows=view.db.execute('''SELECT g.white,g.black,coalesce(a.id=g.official AND g.invalid=0,0),
             a.started,a.ended,a.mode,a.result,a.reason
             FROM games g CROSS JOIN attempts a ON a.gid=g.id
             WHERE g.tid=? ORDER BY a.started''',(tid,))
        rows.row_factory=None
        for white,black,counts,started,ended,mode,result,reason in rows:
            if started_at is None:started_at=started
            cutoff=ended if ended is not None else self.clock
            if ended is None:running+=1
            elif ended_at is None or ended>ended_at:ended_at=ended
            # Negative-duration legacy timestamps require the full event
            # sweep. Bound even malformed simultaneous activity in old data.
            if peak is not None:
                if cutoff<started or len(ends)>16384:
                    peak=None
                    ends.clear()
                else:
                    while ends and ends[0]<=started:heappop(ends)
                    if cutoff>started:
                        heappush(ends,cutoff)
                        if len(ends)>peak:peak=len(ends)
            total+=1
            modes[mode]+=1
            if result=='*':interrupted+=1
            if not counts:
                if ended is not None and result in outcomes:archived+=1
                continue
            official+=1
            if progress and not official%4096:
                progress(official,target)
            results[result]+=1
            reasons[reason]+=1
            outcome=outcomes[result]
            if white in selected:colors[white]['white'][outcome]+=1
            if black in selected:colors[black]['black'][2-outcome]+=1
            if matrix is not None and (white in selected or black in selected):
                matrix[white,black,result]+=1
        self.timing=dict(first_start=started_at,last_end=ended_at,running=running if total else None,attempts=total)
        self.peaks=None if peak is None else {'Games':peak} if total else {}
        self.overview=dict(colors=dict(colors),
            matchups=[dict(white=a,black=b,result=result,n=count)
                      for (a,b,result),count in sorted((matrix or {}).items())],
            attempts=dict(total=total,official=official,running=running,
                          interrupted=interrupted,archived=archived))
        self.results=[{'result':k,'n':v} for k,v in sorted(results.items())]
        self.terminations=[{'reason':k,'n':v} for k,v in sorted(reasons.items(),key=lambda kv:(-kv[1],kv[0] or ''))]
        self.attempts=[{'mode':k,'n':v} for k,v in sorted(modes.items())]
        self.interrupted=interrupted
        if progress:
            progress(official,target)
