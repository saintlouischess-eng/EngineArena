"""Resource admission with bounded lookahead over the implicit static schedule.

Skipped pairs remain implicit; only a chosen pair is materialized, with both
colors and its original number/opening. The ordinary cursor later catches up.
Scan cursors are disposable: recovery needs only existing games and settings.
"""
from functools import lru_cache
from contextlib import nullcontext
import time
from .opening_history import Blocked
import json

from .models import static_pair,scheduled_pairs
from .opening_policy import round_pair
from .resources import fits,game_cost
from .schedule_order import canonical

DYNAMIC={'swiss','knockout','double_elimination','ladder'}


def no_more_capacity(new,old):
    """Previously rejected costs remain rejected if available resources shrink."""
    return (new['threads']>=old['threads'] and new['memory_mb']>=old['memory_mb']
            and all(new['gpu'].get(group,0)>=count for group,count in old['gpu'].items()))


def dispatch_match(store,tid,used,admission,count):
    """A two-engine match has the same resource cost in both colours.

    Fetch an ordered, bounded group in one transaction. This fast path
    does not participate in queue sharing or adaptive scheduling.
    """
    import chess
    from .store import encode
    from .openings import tournament_clocks
    if count<=0:
        return [],''
    t=store.runtime_tournament(tid)
    settings=t['settings']
    if settings['format']!='match' or t['slot_count']!=2:
        raise ValueError('Match reservations require exactly two players')
    if t['state']!='running' or t['dependency']:
        return [],''
    profiles=[store.participant(tid,i) for i in range(2)]
    cost=game_cost(*profiles,settings['ponder'])
    rows=store.rows("""SELECT * FROM games WHERE tid=? AND state='pending' AND invalid=0
                    ORDER BY schedule_index,number LIMIT ?""",(tid,min(count,32)))
    occupied=dict(used,gpu=dict(used['gpu']))
    choices=[]
    reason=''
    for row in rows:
        allowed,reason=fits(cost,occupied,admission)
        if not allowed:
            break
        wp,bp=profiles[row['white']],profiles[row['black']]
        opening=json.loads(row['opening'])
        clocks=tournament_clocks(settings,opening,wp,bp)
        initial=encode({side:clocks[color].snapshot()|{'elapsed':0}
                        for side,color in (('white',chess.WHITE),('black',chess.BLACK))})
        choices.append((row,wp,bp,opening,initial))
        occupied['threads']+=cost['threads']
        occupied['memory_mb']+=cost['memory_mb']
        for k,n in cost['gpu'].items():
            occupied['gpu'][k]=occupied['gpu'].get(k,0)+n
    batch=[]
    if choices:
        with store.tx():
            for row,wp,bp,opening,initial in choices:
                turn=getattr(store,'cpu_turn',None)
                if turn and not turn.choose(wp,bp,settings['ponder']):
                    reason=''
                    break
                try:
                    game=store._claim_row(row,opening,initial)
                except Blocked:
                    if batch:break
                    raise
                batch.append((game|{'starting_clocks_saved':True},wp,bp))
    return batch,reason


class RoundReservations:
    """A single transaction on the store actor. This state never crosses an await."""
    def __init__(self, store, tournament):
        self.store = store
        self.t = tournament
        self.profiles = {}

    def profile(self, slot):
        if slot not in self.profiles:
            self.profiles[slot] = self.store.participant(self.t['id'], slot)
        return self.profiles[slot]

    def take(self, gid):
        from .store import encode
        from .openings import tournament_clocks
        import chess
        # The same single-writer transaction just checked resource eligibility,
        # active slots, dependency and tournament state for this game.
        row = self.store.one("""SELECT * FROM games
            WHERE id=? AND tid=? AND state='pending' AND invalid=0""", (gid, self.t['id']))
        if not row:
            raise RuntimeError('Selected round-robin game is no longer pending.')
        opening = json.loads(row['opening'])
        clocks = tournament_clocks(self.t['settings'], opening,
                                   self.profile(row['white']), self.profile(row['black']))
        initial = encode({side: clocks[color].snapshot() | {'elapsed': 0}
                          for side, color in (('white', chess.WHITE), ('black', chess.BLACK))})
        result = self.store._claim_row(row, opening, initial)
        return result | {'starting_clocks_saved': True}


def dispatch_round_robin(store, tid, used, admission, count, scan=None, limit=256):
    """Use the ordinary scheduler for every decision, grouping only the commit.

    Later decisions can see the running games reserved earlier in the batch.
    That matters for newly admitted players that catch up to a moving average.
    Limit both the number of reservations and time before yielding the writer.
    Parallel queues and other tournament formats retain their own dispatch.
    """
    t = store.runtime_tournament(tid)
    if t['settings']['format'] != 'round_robin' or '_local_used' in admission:
        raise ValueError('Round-robin reservations require a standalone resource budget.')
    if count <= 0 or t['state'] != 'running' or t['dependency']:
        return dict(game=None, scan=None, exhausted=True, reason='')
    batch = RoundReservations(store, t)
    occupied = used
    chosen = []
    # These optional cursors track fairness across successive admissions.
    # Restore them along with the SQLite rollback if a write fails.
    keys = ('rr_priority_pending', 'rr_priority_cursors', 'rr_turns', 'rr_priority_last',
            'rr_priority_credit', 'rr_priority_return')
    prior = {key: getattr(store, key, {}).copy() for key in keys}
    try:
        with store.tx():
            started = time.monotonic()
            for _ in range(min(32, count)):
                try:
                    selected = dispatch(store, tid, occupied, admission, scan, limit, group=batch)
                except Blocked:
                    if chosen:break
                    raise
                scan = selected['scan']
                if not selected['game']:
                    break
                wp, bp = selected['white'], selected['black']
                chosen.append((selected['game'], wp, bp))
                cost = game_cost(wp, bp, t['settings']['ponder'])
                gpu = dict(occupied['gpu'])
                for key, value in cost['gpu'].items():
                    gpu[key] = gpu.get(key, 0) + value
                # Keep the earlier signature immutable for the lookahead cursor.
                occupied = dict(threads=occupied['threads'] + cost['threads'],
                                memory_mb=occupied['memory_mb'] + cost['memory_mb'], gpu=gpu)
                if time.monotonic() - started >= .025:
                    break
    except BaseException:
        for key, value in prior.items():
            setattr(store, key, value)
        raise
    if not chosen:
        return selected
    game, white, black = chosen[0]
    return dict(game=game, white=white, black=black, additional=chosen[1:],
                scan=scan, exhausted=False, reason='')


def dispatch(store,tid,used,admission,scan=None,limit=256,dry_run=False,*,group=None):
    t=group.t if group is not None else store.runtime_tournament(tid)
    s=t['settings'];legs=2 if s['paired'] else 1
    empty={'game':None,'scan':None,'exhausted':True,'reason':''}
    if t['state']!='running' or t['dependency']:return empty
    turn=getattr(store,'cpu_turn',None)
    if turn and turn.config['enabled'] and not turn.free:
        turn.reason='Waiting for shared CPUs'
        return empty|{'exhausted':False}
    from .sequential import frozen
    diagnostic_only=s['format']=='sprt' and frozen(store,tid)
    previous=scan
    signature=(used,admission,t['round'],t.get('setup_revision',0))
    compatible=scan and scan['signature'][1:]==signature[1:]
    if not compatible or not no_more_capacity(used,scan['signature'][0]):
        scan={'signature':signature,'pending_after':(-2,-1),'phase':'pending','future':t['cursor'],'reason':''}
    else:
        scan=dict(scan)
        if scan['signature']!=signature:scan.update(pending_after=(-2,-1),phase='pending',signature=signature)
        scan['future']=max(scan['future'],t['cursor'])

    @lru_cache(maxsize=256)
    def profile(slot):return group.profile(slot) if group is not None else store.participant(tid,slot)

    def eligible(a,b):
        if active_slots is not None and (a not in active_slots or b not in active_slots):return False
        cost=game_cost(profile(a),profile(b),s['ponder'])
        allowed,why=fits(cost,used,admission)
        if allowed and '_local_used' in admission:
            allowed,why=fits(cost,admission['_local_used'],admission['_local_limits'])
        if allowed and turn and not turn.choose(profile(a),profile(b),s['ponder']):
            # A peer workspace can release CPUs without a local budget change.
            # Never turn temporary contention into a pause or a rated loss.
            scan['reason']=''
            return False
        if not allowed and not scan['reason']:scan['reason']=why
        return allowed

    active_slots=set(s['rr_active_slots']) if 'rr_active_slots' in s else None

    def rewind_pending(state):return dict(state,phase='pending',pending_after=(-2,-1))

    def claim(gid,from_pending=False):
        if dry_run:
            g=store.one('SELECT * FROM games WHERE id=?',(gid,))
            return empty|{'game':g,'white':profile(g['white']),'black':profile(g['black'])}
        g=group.take(gid) if group is not None else store.claim(tid,gid)
        # A GPU finishing and immediately being replaced should not discard an
        # in-progress lookahead under the occupied-GPU budget. The next dispatch
        # revalidates its budget before reusing it. Always recheck pending games.
        resume=previous if from_pending and compatible else scan
        return empty|{'game':g,'scan':rewind_pending(resume),'white':profile(g['white']),'black':profile(g['black'])} if g else empty

    from .rr_priority import choose
    priority=choose(store,t,eligible,claim,limit,dry_run,in_transaction=group is not None)
    if priority:return priority

    # Prefer the earliest eligible recorded game, including retries and replays.
    if scan['phase']=='pending':
        rows=store.rows("SELECT id,number,schedule_index,white,black FROM games WHERE tid=? AND state='pending' AND invalid=0 AND (schedule_index,number)>(?,?)"+(" AND mode='diagnostic'" if diagnostic_only else '')+" ORDER BY schedule_index,number LIMIT ?",(tid,*scan['pending_after'],limit))
        for g in rows:
            scan['pending_after']=(g['schedule_index'],g['number'])
            if eligible(g['white'],g['black']):return claim(g['id'],True)
        if len(rows)==limit:return empty|{'scan':scan,'exhausted':False}
        scan['phase']='future'

    # Dependent formats may only dispatch games from their committed round plan.
    if s['format'] in DYNAMIC or diagnostic_only:return empty|{'reason':'' if turn and turn.blocked else scan['reason']}
    total=t['schedule_total']//legs;decoder=round_pair if s.get('opening_policy')=='round' else static_pair
    # With shared-round openings, matchups repeat every single schedule cycle.
    # If every pairing fails admission for a full cycle, later cycles cannot fit.
    period=scheduled_pairs(t['slot_count'],s['format'],1,s['candidates']) if s['format']!='custom' else None
    checked=0
    while scan['future']<total and checked<limit:
        from .custom_matchups import pair,decode
        position=scan['future'];k=canonical(position,t['slot_count'],s);a,b,rep=pair(k,t['slot_count'],s);checked+=1
        if not eligible(a,b):
            if s.get('rr_extensions'):
                scan['future']=position+1
                continue  # Segment permutations have different skip boundaries.
            legacy=s.get('schedule_order','legacy')=='legacy'
            scan['future']=position+1
            if s.get('schedule_order')=='matchup':
                scan['future']=decode(position,s)[3] if s['format']=='custom' else min(total,(position//s['cycles']+1)*s['cycles'])
            if s['format'] in ('match','sprt'):scan['future']=total
            if legacy and decoder is not round_pair:scan['future']=min(total,(k//s['cycles']+1)*s['cycles'])
            if legacy and s['format']=='custom':scan['future']=decode(k,s)[3]
            elif (legacy and decoder is round_pair) or (s.get('schedule_order')=='balanced' and s['format']!='custom'):
                scan['blocked_run']=scan.get('blocked_run',0)+1
                if scan['blocked_run']>=period:scan['future']=total
            continue
        scan['blocked_run']=0;scan['future']=position+1
        if store.one('SELECT id FROM games WHERE tid=? AND pair_no=? LIMIT 1',(tid,k)):continue
        if dry_run:return empty|{'game':{'planned_pair':k},'white':profile(a),'black':profile(b)}
        with (nullcontext() if group is not None else store.tx()):
            store._insert_pair(tid,k,a,b,rep,s,fixed_colors=s['format']=='custom' or bool(s.get('rr_extensions')),schedule_index=position)
        g=store.one('SELECT id FROM games WHERE tid=? AND pair_no=? ORDER BY leg LIMIT 1',(tid,k))
        return claim(g['id'])
    exhausted=scan['future']>=total
    if turn and turn.blocked:scan['reason']=''
    return empty|{'scan':rewind_pending(scan) if exhausted else scan,'exhausted':exhausted,'reason':scan['reason']}
