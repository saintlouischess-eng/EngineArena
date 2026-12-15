"""Bounded newcomer admission, using the ordinary resource checks and claims."""
import json
from contextlib import nullcontext


def admission_rules(store,t):
    """Recover earlier admission policies without rewriting schedule identities.

    Old releases stored only the latest rule, but archived it before each roster
    revision. Reconstruct those choices once per setup revision; future segments
    carry their policy explicitly. Unknown legacy policies keep ordinary order.
    """
    s=t['settings'];latest=s.get('rr_admission');segments=s.get('rr_extensions',[])
    if not segments:return [latest] if latest else []
    key=(t['id'],t.get('setup_revision',0))
    cached=getattr(store,'rr_admission_rules',{})
    if key in cached:return cached[key]
    modes={}
    if any('admission_mode' not in v for v in segments):
        for r in store.rows('''SELECT json_extract(body,'$.settings.rr_admission.start') start,
          json_extract(body,'$.settings.rr_admission.end') end,
          json_extract(body,'$.settings.rr_admission.mode') mode
          FROM rr_revisions WHERE tid=? ORDER BY revision''',(t['id'],)):
            if r['start'] is not None:modes[r['start'],r['end']]=r['mode']
    rules=[]
    for v in segments:
        mode=v.get('admission_mode',modes.get((v['start'],v['end']),'after_existing'))
        if latest and (latest['start'],latest['end'])==(v['start'],v['end']):mode=latest['mode']
        start=v.get('new_start',v['old'])
        rules.append(dict(start=v['start'],end=v['end'],mode=mode,
          old_slots=v.get('old_slots',list(range(v['old']))),new_slots=list(range(start,start+v['added']))))
    # Drop superseded cache entries for this tournament, not other tournaments.
    cached={k:v for k,v in cached.items() if k[0]!=t['id']};cached[key]=rules
    store.rr_admission_rules=cached
    return rules


def choose(store,t,eligible,claim,limit,dry_run=False,*,in_transaction=False):
    tid=t['id'];s=t['settings'];rules=admission_rules(store,t)
    if not rules:return None
    active=set(s.get('rr_active_slots',range(t['slot_count'])))
    rules=[dict(r,old_slots=[v for v in r['old_slots'] if v in active],
                 new_slots=[v for v in r['new_slots'] if v in active]) for r in rules
           if r['mode'] in ('catch_up','balanced')]
    rules=[r for r in rules if r['new_slots']]
    if not rules:return None
    # Read counts once, even after many successive replacements. Include games
    # already in flight so filling the available slots does not overshoot.
    counts={r['a']:r['n'] for r in store.rows('''SELECT a,w+d+l n FROM aggregates
      WHERE tid=? AND a IN (SELECT value FROM json_each(?)) AND b=-1''',(tid,json.dumps(sorted(active))))}
    for g in store.rows("SELECT white,black FROM games WHERE tid=? AND invalid=0 AND state='running'",(tid,)):
        for slot in (g['white'],g['black']):counts[slot]=counts.get(slot,0)+1
    turns=getattr(store,'rr_turns',{});ordinary_turn=bool(turns.get(tid));candidates=[]
    for rule in rules:
        if rule['mode']=='balanced':
            if not ordinary_turn:candidates.append((0,rule,None))
            continue
        old=rule['old_slots'];target=sum(counts.get(v,0) for v in old)/len(old) if old else 0
        lagging={v for v in rule['new_slots'] if counts.get(v,0)<target}
        if lagging:candidates.append((max(target-counts.get(v,0) for v in lagging),rule,lagging))
    if ordinary_turn and not dry_run:turns[tid]=False
    last=getattr(store,'rr_priority_last',{}).get(tid,-1)
    candidates.sort(key=lambda v:(-v[0],v[1]['start']<=last,v[1]['start']))
    # Keep the shared lookahead bounded while letting a blocked cohort yield to
    # another eligible one. Cursors are disposable and restart-safe.
    budget=max(1,limit//max(1,len(candidates)))
    for _,rule,lagging in candidates:
        def allowed(a,b):return (lagging is None or a in lagging or b in lagging) and eligible(a,b)
        result=choose_rule(store,t,rule,allowed,claim,budget,dry_run,lagging,in_transaction=in_transaction)
        if result:
            if result.get('game') and not dry_run:
                rotation=getattr(store,'rr_priority_last',{});rotation[tid]=rule['start'];store.rr_priority_last=rotation
            return result
    return None


def choose_rule(store,t,rule,eligible,claim,limit,dry_run,lagging=None,*,in_transaction=False):
    tid=t['id'];s=t['settings'];turns=getattr(store,'rr_turns',{})
    def picked(gid):
        result=claim(gid,True)
        if result.get('game') and not dry_run:
            turns[tid]=True;store.rr_turns=turns
        return result
    key=(tid,rule['start']);pending_cursors=getattr(store,'rr_priority_pending',{})
    after=pending_cursors.get(key,-1)
    sql="SELECT id,number,white,black FROM games WHERE tid=? AND invalid=0 AND state='pending' AND pair_no>=? AND pair_no<? AND number>?"
    args=(tid,rule['start'],rule['end'],after)
    if lagging is not None:
        sql+=' AND (white IN (SELECT value FROM json_each(?)) OR black IN (SELECT value FROM json_each(?)))'
        raw=json.dumps(sorted(lagging));args+=(raw,raw)
    pending=store.rows(sql+' ORDER BY number LIMIT ?',(*args,limit))
    for g in pending:
        if not dry_run:pending_cursors[key]=g['number'];store.rr_priority_pending=pending_cursors
        if eligible(g['white'],g['black']):return picked(g['id'])
    if not dry_run and len(pending)<limit:pending_cursors[key]=-1;store.rr_priority_pending=pending_cursors
    from .tournament_extend import pair,canonical
    cursors=getattr(store,'rr_priority_cursors',{})
    position=max(rule['start'],cursors.get(key,rule['start']))
    stop=min(rule['end'],position+limit)
    # Priority admissions always spread the newcomer matchups by pairing round.
    ordered=s|{'schedule_order':'balanced'}
    for pos in range(position,stop):
        if not dry_run:cursors[key]=pos+1;store.rr_priority_cursors=cursors
        k=canonical(pos,t['slot_count'],ordered);a,b,r=pair(k,t['slot_count'],s)
        if store.one('SELECT 1 FROM games WHERE tid=? AND pair_no=? LIMIT 1',(tid,k)):continue
        if not eligible(a,b):continue
        if dry_run:return {'game':{'planned_pair':k},'white':store.participant(tid,a),'black':store.participant(tid,b),'scan':None,'exhausted':False,'reason':''}
        with (nullcontext() if in_transaction else store.tx()):
            store._insert_pair(tid,k,a,b,r,s,fixed_colors=True,schedule_index=pos)
        g=store.one('SELECT id FROM games WHERE tid=? AND pair_no=? ORDER BY leg LIMIT 1',(tid,k))
        return picked(g['id'])
    if not dry_run and stop>=rule['end']:cursors[key]=rule['start'];store.rr_priority_cursors=cursors
    return None
