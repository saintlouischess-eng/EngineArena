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


def _catchup_order(store, tid, candidates, counts, legs):
    """Give new admissions a start, then share by underplayed entrants.

    Each regular turn earns one unit of credit, divided over the lagging
    entrants. The selected group pays one unit. Keep at most one turn in
    reserve for a blocked group. Counts, not a cursor, decide whether a
    group still qualifies for its opening turn after a restart.
    """
    previous = getattr(store, 'rr_priority_credit', {}).get(tid, {})
    weight = sum(len(lagging) for _, lagging in candidates)
    earned = {}
    order = []
    last = getattr(store, 'rr_priority_last', {}).get(tid, -1)
    for rule, lagging in candidates:
        start = rule['start']
        debut = sum(counts.get(v, 0) for v in rule['new_slots']) < legs
        earned[start] = previous.get(start, 0.) + len(lagging) / weight
        # The latest addition can start even if a much older group's
        # absolute shortfall is larger. A debut consumes no regular turn.
        rank = (0, -start) if debut else (1, -earned[start], start <= last, start)
        order.append((rank, rule, lagging))
    order.sort(key=lambda item: item[0])
    return order, earned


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
    turns=getattr(store,'rr_turns',{});ordinary_turn=bool(turns.get(tid))
    catchup=[];balanced=[]
    for rule in rules:
        if rule['mode']=='balanced':
            if not ordinary_turn:balanced.append(rule)
            continue
        old=rule['old_slots'];target=sum(counts.get(v,0) for v in old)/len(old) if old else 0
        lagging={v for v in rule['new_slots'] if counts.get(v,0)<target}
        if lagging:catchup.append((rule,lagging))
    if ordinary_turn and not dry_run:turns[tid]=False
    last=getattr(store,'rr_priority_last',{}).get(tid,-1)
    candidates,earned=_catchup_order(store,tid,catchup,counts,2 if s['paired'] else 1)
    # Give a reversed opening one turn, even across dispatch batches. Do
    # not bypass the active roster, moving target or resource constraints.
    # If it cannot run, it stays in the ordinary pending queue.
    returns=getattr(store,'rr_priority_return',{})
    partner=returns.get(tid) if dry_run else returns.pop(tid,None)
    if partner and s['paired'] and partner[0]==t.get('setup_revision',0):
        _,start,pair_no=partner
        for _,rule,lagging in candidates:
            if rule['start']!=start:continue
            other=store.one("""SELECT id,white,black FROM games WHERE tid=? AND pair_no=?
                AND leg=1 AND state='pending' AND invalid=0""",(tid,pair_no))
            if other and (other['white'] in lagging or other['black'] in lagging) and eligible(other['white'],other['black']):
                result=claim(other['id'],True)
                if result.get('game') and not dry_run:
                    turns[tid]=True;store.rr_turns=turns
                return result
            break
    balanced.sort(key=lambda r:(r['start']<=last,r['start']))
    candidates.extend(((2,),r,None) for r in balanced)
    # Keep the shared lookahead bounded while letting a blocked cohort yield to
    # another eligible one. Cursors are disposable and restart-safe.
    budget=max(1,limit//max(1,len(candidates)))
    for rank,rule,lagging in candidates:
        def allowed(a,b):return (lagging is None or a in lagging or b in lagging) and eligible(a,b)
        result=choose_rule(store,t,rule,allowed,claim,budget,dry_run,lagging,in_transaction=in_transaction)
        if result:
            if result.get('game') and not dry_run:
                rotation=getattr(store,'rr_priority_last',{});rotation[tid]=rule['start'];store.rr_priority_last=rotation
                game=result['game']
                if lagging is not None and s['paired'] and game['leg']==0:
                    returns[tid]=(t.get('setup_revision',0),rule['start'],game['pair_no'])
                    store.rr_priority_return=returns
                if rank[0]==1:
                    earned[rule['start']]-=1
                    credits=getattr(store,'rr_priority_credit',{})
                    # Replace the inner mapping so a batch rollback can restore it.
                    credits[tid]={k:max(-1.,min(1.,v)) for k,v in earned.items()}
                    store.rr_priority_credit=credits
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
    if key not in cursors and lagging is not None:
        # A cold cursor can spend many turns scanning materialized pairs.
        # Start just past the high water mark; pending legs were checked
        # above. The normal wrap still visits holes left by resource limits.
        row=store.one('SELECT max(pair_no) AS hi FROM games WHERE tid=? AND pair_no>=? AND pair_no<?',
                      (tid,rule['start'],rule['end']))
        if row and row['hi'] is not None and row['hi']+1<rule['end']:
            position=row['hi']+1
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
