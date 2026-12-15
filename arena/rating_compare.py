"""Two-configuration diagnostic using exactly the rating list's evidence.

The saved reference and result records never change. For uncertainty in a
difference, refit with the second configuration as a temporary zero. This is
the same finite component, with covariance accounted for. A second diagnostic
removes their direct encounters entirely, then checks connectivity again.
"""
from __future__ import annotations

import math
import time

from .ratings import fit_pool,estimate,logistic,SCALE
from .stats import critical_value


def direct_record(db,query,category):
    from .rating_center_report import selection
    if not query.get('first') and not query.get('second'):return None
    a,b=query.get('first'),query.get('second')
    if not a or not b or a==b:
        raise ValueError('Choose two distinct engine configurations.')
    cte,params=selection(query,category)
    rows=db.execute(cte+'''SELECT white,result,count(*) n FROM selected
       WHERE (white=? AND black=?) OR (white=? AND black=?) GROUP BY white,result''',
       (*params,a,b,b,a))
    record={'wins':0,'draws':0,'losses':0,'white_games':0,'black_games':0}
    for white,result,count in rows:
        record['white_games' if white==a else 'black_games']+=count
        won=(white==a)==(result=='1-0')
        record['draws' if result=='1/2-1/2' else 'wins' if won else 'losses']+=count
    record['games']=record['white_games']+record['black_games']
    record['points']=record['wins']+record['draws']/2
    record['score_pct']=100*record['points']/record['games'] if record['games'] else None
    return record


def score_summary(hist,confidence):
    samples=sum(sum(h) for h in hist)
    empty=dict(samples=samples,score_pct=None,ci_pct=None,conservative_pct=None)
    if not samples:return empty
    values=[(i/(len(h)-1),v) for h in hist for i,v in enumerate(h)]
    mean=sum(grade*freq for grade,freq in values)/samples
    def bounds(radius):return [100*max(0,mean-radius),100*min(1,mean+radius)]
    radius=math.sqrt(math.log(2/(1-confidence/100))/(2*samples))
    result=empty|dict(score_pct=100*mean,conservative_pct=bounds(radius))
    if samples>1:
        ss=sum(freq*(grade-mean)**2 for grade,freq in values)
        if ss:
            result['ci_pct']=bounds(critical_value(confidence)*math.sqrt(ss/(samples*(samples-1))))
    return result


def estimate_between(n,observations,a,b,confidence):
    fit=fit_pool(n,observations,b)
    value=estimate(fit,a,b,0.,confidence)
    elo=value.get('delta')
    bounds=value.get('ci')
    return dict(delta=elo,ci=bounds,los=value.get('los'),status=value['status'],
        fitted_samples=fit['fit_samples'],finite_entries=len(fit['members']) if fit['status']=='ok' else 0,
        score_pct=100*logistic(elo/SCALE) if elo is not None else None,
        score_ci_pct=[100*logistic(x/SCALE) for x in bounds] if bounds else None)


def entry_summary(row):
    return {k:row.get(k) for k in ('id','rank','name','short_id','profile_names','rating','games','status')}


def compare(values,rows,q,category,record,confidence,pool):
    source=dict(pool=pool['name'],category=category,revision=pool['revision'],confidence=confidence,
        snapshot=time.time(),range_elo=(values.get('opponent_range') or {}).get('elo'),
        filters={k:q[k] for k in ('event','season','tid','hardware','conditions','failures') if q.get(k)})
    if record is None:
        ordered=sorted(rows,key=lambda row:(row.get('rank') or math.inf,row['name'].casefold(),row['id']))
        return source|dict(choices=[entry_summary(r) for r in ordered])
    lookup={r['id']:r for r in rows}
    left,right=q.get('first'),q.get('second')
    if left not in lookup or right not in lookup:
        raise ValueError('A selected configuration is no longer in this rating view. Refresh and choose again.')
    a,b=values['index'][left],values['index'][right]
    n=len(values['ordered'])
    opponents={a:{},b:{}}
    direct=[[0]*3,[0]*5]
    indirect=[]
    for x,y,bins in values['observations']:
        if (x==a and y==b) or (x==b and y==a):
            dest=direct[1 if len(bins)==5 else 0]
            for i,v in enumerate(bins if x==a else bins[::-1]):
                dest[i]+=v
            continue
        indirect.append((x,y,bins))
        if x not in opponents and y not in opponents:continue
        seat,opponent=(x,y) if x in opponents else (y,x)
        count=sum(bins)
        if not count:continue
        points=sum(i*v for i,v in enumerate(bins if seat==x else bins[::-1]))/(len(bins)-1)
        pair=opponents[seat].setdefault(opponent,[0,0,0.])
        pair[0]+=count;pair[1]+=count*(2 if len(bins)==5 else 1);pair[2]+=points
    common=sorted(opponents[a].keys() & opponents[b].keys())
    def exposure(k):
        vs=opponents[k]
        return dict(games=sum(vs[j][1] for j in common),samples=sum(vs[j][0] for j in common),
                    score_pct=100*math.fsum(vs[j][2]/vs[j][0] for j in common)/len(common) if common else None)
    direct_stats=score_summary(direct,confidence)
    direct_stats.update(pairs=sum(direct[1]),unpaired=sum(direct[0]),
             games=2*sum(direct[1])+sum(direct[0]),pentanomial=direct[1],trinomial=direct[0])
    if lookup[left].get('rating') is not None and lookup[right].get('rating') is not None:
        gap=estimate_between(n,values['observations'],a,b,confidence)
    else:
        gap=dict(delta=None,ci=None,los=None,status='not_calibrated',score_pct=None,score_ci_pct=None)
    # An opponent-range baseline itself uses the direct results. Reusing
    # those restrictions would introduce leakage into the holdout view.
    held_out=(None if source['range_elo'] else estimate_between(n,indirect,a,b,confidence))
    return source|dict(first=entry_summary(lookup[left]),second=entry_summary(lookup[right]),
        record=record,direct=direct_stats,gap=gap,field_only=held_out,
        common=dict(opponents=len(common),first=exposure(a),second=exposure(b)),
        sampling=values['sampling'])
