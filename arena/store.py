from __future__ import annotations
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time
import uuid
import chess
import chess.pgn
from .models import FAILURES, TimeControl, scheduled_pairs, static_pair
from .stats import summarize, sprt_llr

def encode(v): return json.dumps(v,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def uid(): return uuid.uuid4().hex
def now(): return time.time()

DEFAULTS={'format':'match','cycles':10,'paired':True,'rounds':5,'candidates':1,'concurrency':28,'seed':7970,
 'time_control':{'kind':'fischer','seconds':180,'increment':2},'startup_timeout':30,'readiness_timeout':30,
 'hang_timeout':300,'stop_timeout':3,'tolerance':.05,'overhead':0,'retry_limit':0,'retry_reasons':list(FAILURES),
 'max_plies':0,'claim_draws':True,'annotations':True,'chess960':False,'opening_order':'sequential','opening_policy':'legacy',
 'resign_cp':0,'resign_plies':6,'draw_cp':0,'draw_plies':12,'draw_after':80,'ponder':False,
 'syzygy_path':'','sprt':{'elo0':0,'elo1':5,'alpha':.05,'beta':.05}}
DEFAULTS.update(cpu_budget=0,memory_budget_mb=0,gpu_limits={})
DEFAULTS.update(schedule_order='legacy',schedule_seed=7970)
DEFAULTS.update(seeding='input',tiebreaks=['wins','seed'],bye_score=1,knockout_tiebreak='continuous',playoff_limit=3,playoff_cycles=1,playoff_fallback='seed',swiss_rematches=False,ladder_swap='adjacent',ladder_distance=1)

class SavingError(RuntimeError): pass

class Store:
    """Single writer, FULL WAL durability. Every public mutation is transactional.

    Scheduling stores a cursor plus only a small ready window. Tournament profiles
    are immutable snapshots; editing the registry never changes a running test.
    """
    def __init__(self,folder,*,defer_maintenance=False,startup_progress=None,defer_periodic_check=None,_checking_copy=False,strict_openings=False):
        def progress(phase):
            if startup_progress:
                try:startup_progress(phase)
                except Exception:pass # Diagnostics must never change storage/recovery behavior.
        progress('Opening saved workspace')
        self.folder=Path(folder).resolve();self.folder.mkdir(parents=True,exist_ok=True)
        if not _checking_copy and (self.folder/'.copy-in-progress.json').exists():
            raise SavingError('This is an unfinished compact copy. Resume conversion from the original workspace.')
        self.path=self.folder/'arena.sqlite3';self.warning='';self.failure='';self.revision=0;self.backup_lock=threading.Lock()
        self.backup_revision=-1;self.backup_file=None;self.backup_signature=None
        self.data_revision=0
        self.backup_state={'phase':'waiting','percent':None,'completed_at':None,'duration_seconds':None}
        self.progress_callback=None
        self.lock=open(self.folder/'writer.lock','a+b')
        try:
            if os.name=='nt':
                import msvcrt
                self.lock.seek(0);self.lock.write(b'0');self.lock.flush();self.lock.seek(0)
                msvcrt.locking(self.lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.lock.close();raise RuntimeError('This data folder is already open by another worker')
        from .clean_shutdown import consume,CHECK_INTERVAL,restore_backup_hint,verify_database
        receipt=consume(self.folder,self.path)
        self.checked_at=receipt.get('checked_at',0) if receipt else 0
        verified_now=False
        # sqlite3.connect silently creates an empty file when the database was
        # lost in transit or during a failed disk operation. Never present that
        # as a new workspace if the original recovery ring is still there.
        if not self.path.exists() or self.path.stat().st_size==0:
            if any((self.folder/'backups').glob('recovery-*.sqlite3')):
                progress('Recovering the verified backup')
                try:self._restore(startup_progress)
                except BaseException:
                    self.lock.close()
                    raise
                receipt=None
            elif any((self.folder/'records').glob('*.eag')):
                self.lock.close()
                raise SavingError('The working database is missing. The game history was preserved. Restore the complete workspace folder before reopening.')
        self.db=sqlite3.connect(self.path,isolation_level=None,timeout=30)
        self.db.row_factory=sqlite3.Row
        try:
            check_age = now() - self.checked_at
            if not receipt or self.checked_at <= 0 or not 0 <= check_age < CHECK_INTERVAL:
                routine = bool(receipt and self.checked_at > 0 and check_age >= CHECK_INTERVAL)
                request = defer_periodic_check if routine else None
                progress('Checking database integrity (routine)' if request is not None else 'Checking database integrity')
                if verify_database(self.db, request):
                    self.checked_at = now()
                    verified_now=True
                else:
                    progress('Routine database check deferred')
        except sqlite3.DatabaseError:
            progress('Recovering the verified backup')
            self.db.close()
            try:self._restore(startup_progress)
            except BaseException:
                self.lock.close()
                raise
            self.db=sqlite3.connect(self.path,isolation_level=None,timeout=30);self.db.row_factory=sqlite3.Row
            receipt=None;self.checked_at=now();verified_now=True
        progress('Loading workspace tables')
        from . import game_archive
        game_archive.register(self.db)
        self.db.execute('PRAGMA journal_mode=WAL');self.db.execute('PRAGMA synchronous=FULL')
        # Bound the writer's working set independently of tournament length.
        # SQLite allocates on demand. Small readers retain the default cache.
        self.db.execute('PRAGMA cache_size=-16384')
        self.db.execute('PRAGMA journal_size_limit=33554432')
        self.db.execute('PRAGMA foreign_keys=ON');self.db.execute('PRAGMA busy_timeout=30000')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY,name TEXT NOT NULL,body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS presets(name TEXT PRIMARY KEY,body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS positions(name TEXT PRIMARY KEY,body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS report_revisions(tid TEXT PRIMARY KEY,revision INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS rating_anchors(tid TEXT PRIMARY KEY,slot INTEGER NOT NULL,rating REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS preferences(name TEXT PRIMARY KEY,body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tournaments(id TEXT PRIMARY KEY,name TEXT NOT NULL,settings TEXT NOT NULL,
          state TEXT NOT NULL DEFAULT 'paused',created REAL,total INTEGER NOT NULL,cursor INTEGER NOT NULL DEFAULT 0,
          round INTEGER NOT NULL DEFAULT 0,dependency TEXT NOT NULL DEFAULT '',note TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS participants(tid TEXT,slot INTEGER,profile TEXT NOT NULL,PRIMARY KEY(tid,slot));
        CREATE TABLE IF NOT EXISTS games(id TEXT PRIMARY KEY,tid TEXT NOT NULL,number INTEGER NOT NULL,pair_no INTEGER NOT NULL,
          leg INTEGER NOT NULL,a INTEGER NOT NULL,b INTEGER NOT NULL,white INTEGER NOT NULL,black INTEGER NOT NULL,
          round INTEGER NOT NULL DEFAULT 0,opening TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'pending',
          mode TEXT NOT NULL DEFAULT 'original',official TEXT,invalid INTEGER NOT NULL DEFAULT 0,
          UNIQUE(tid,number));
        CREATE INDEX IF NOT EXISTS games_queue ON games(tid,state,invalid,number);
        CREATE INDEX IF NOT EXISTS games_pair ON games(tid,pair_no,invalid);
        CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY,gid TEXT NOT NULL,seq INTEGER NOT NULL,mode TEXT NOT NULL,
          started REAL NOT NULL,ended REAL,result TEXT,reason TEXT,detail TEXT,clocks TEXT,identity TEXT,
          UNIQUE(gid,seq));
        -- The UNIQUE(gid,seq) index above already covers game lookups.
        -- Do not allocate a second copy per attempt on new workspaces.
        CREATE TABLE IF NOT EXISTS moves(aid TEXT,ply INTEGER,uci TEXT,san TEXT,fen TEXT,elapsed REAL,clocks TEXT,info TEXT,
          PRIMARY KEY(aid,ply));
        CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY,aid TEXT,line TEXT,created REAL);
        CREATE TABLE IF NOT EXISTS delay_reviews(aid TEXT PRIMARY KEY,tid TEXT,ended REAL,failed INTEGER,body TEXT);
        CREATE INDEX IF NOT EXISTS review_event ON delay_reviews(tid,failed DESC,ended DESC);
        CREATE TRIGGER IF NOT EXISTS review_cleanup AFTER DELETE ON attempts
          BEGIN DELETE FROM delay_reviews WHERE aid=old.id; END;
        CREATE INDEX IF NOT EXISTS logs_attempt ON logs(aid,id);
        CREATE TABLE IF NOT EXISTS aggregates(tid TEXT,a INTEGER,b INTEGER,w INTEGER DEFAULT 0,d INTEGER DEFAULT 0,l INTEGER DEFAULT 0,
          p0 INTEGER DEFAULT 0,p1 INTEGER DEFAULT 0,p2 INTEGER DEFAULT 0,p3 INTEGER DEFAULT 0,p4 INTEGER DEFAULT 0,PRIMARY KEY(tid,a,b));
        CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT,aid TEXT UNIQUE,stream TEXT,pgn TEXT);
        CREATE INDEX IF NOT EXISTS outbox_stream_cursor ON outbox(stream,id);
        CREATE TABLE IF NOT EXISTS exports(stream TEXT PRIMARY KEY,last_id INTEGER NOT NULL DEFAULT 0,offset INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS pgn_rebuild(stream TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,tid TEXT,created REAL,action TEXT,body TEXT);
        CREATE TABLE IF NOT EXISTS round_state(tid TEXT,round INTEGER,body TEXT,PRIMARY KEY(tid,round));
        CREATE TABLE IF NOT EXISTS opening_suites(tid TEXT,round INTEGER,stage INTEGER,start INTEGER,count INTEGER,legacy INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(tid,round,stage));
        CREATE TABLE IF NOT EXISTS workspace_version(singleton INTEGER PRIMARY KEY CHECK(singleton=1),identity TEXT NOT NULL,revision INTEGER NOT NULL);
        ''')
        self.db.execute('INSERT OR IGNORE INTO workspace_version VALUES(1,?,0)',(uid(),))
        self.workspace_identity=self.db.execute('SELECT identity FROM workspace_version WHERE singleton=1').fetchone()[0]
        progress('Checking workspace upgrades')
        from .pgn_output import initialize as initialize_pgn_output
        initialize_pgn_output(self)
        from .schedule_order import initialize as initialize_schedule
        initialize_schedule(self)
        restore_backup_hint(self,receipt)
        from .storage import initialize as initialize_storage
        initialize_storage(self)
        game_archive.initialize(self)
        self.archive_converted=bool(self.one("SELECT 1 FROM preferences WHERE name='archive_converted_v1'"))
        if self.db.execute('SELECT 1 FROM game_archives LIMIT 1').fetchone():
            from .archive_recovery import verify_open
            progress('Verifying completed game history')
            try:
                verify_open(self,verified_now,getattr(startup_progress,'history',None))
            except (OSError,sqlite3.Error) as exc:
                self.db.close();self.lock.close()
                raise SavingError(str(exc)) from exc
        from .adjudication import initialize as initialize_adjudication
        initialize_adjudication(self)
        from .runtime_evidence import initialize as initialize_runtime
        initialize_runtime(self)
        from .activity import initialize as initialize_activity
        initialize_activity(self)
        from .history import initialize as initialize_history
        initialize_history(self)
        from .game_finder import initialize as initialize_finder
        if not self.one("SELECT 1 FROM sqlite_schema WHERE name='finder_blocks' AND type='table'"):
            progress('Indexing saved results')
        initialize_finder(self.db)
        from .experiments import initialize
        initialize(self)
        from .sequential import initialize as initialize_sequential
        initialize_sequential(self)
        from .rankings import initialize as initialize_rankings
        initialize_rankings(self)
        from .reliability import initialize as initialize_reliability
        initialize_reliability(self)
        from .move_books import initialize as initialize_books
        initialize_books(self)
        from .tournament_edit import initialize as initialize_edit
        initialize_edit(self)
        from .tournament_edit import upgrade_unstarted_opening_clocks
        upgrade_unstarted_opening_clocks(self)
        from . import run_settings,opening_catalog
        opening_catalog.initialize(self.db)
        run_settings.initialize(self)
        from .rr_roster import initialize as initialize_rr_roster
        initialize_rr_roster(self)
        from .events import initialize as initialize_events
        initialize_events(self)
        from .tournament_queue import initialize as initialize_queue
        initialize_queue(self)
        progress('Loading saved ratings')
        from .rating_center import initialize as initialize_rating_center
        initialize_rating_center(self)
        from . import opening_history
        self.strict_openings=strict_openings
        opening_history.initialize(self,progress)
        from .player_store import initialize as initialize_player
        initialize_player(self)
        self.schema_version=self.db.execute('PRAGMA schema_version').fetchone()[0]
        if receipt and receipt.get('schema_version')!=self.schema_version:self.backup_revision=-1
        with self.tx():
            if not self.one("SELECT 1 FROM preferences WHERE name='presets_initialized'"):
                self.db.execute('INSERT OR IGNORE INTO presets VALUES(?,?)',('3m + 2s · 1 thread · 1 GB · paired',encode({'time_control':DEFAULTS['time_control'],'threads':1,'hash':1024,'ponder':False,'paired':True})))
                self.db.execute("INSERT INTO preferences VALUES('presets_initialized','true')")
        from .deletion import ledger
        try:
            with contextlib.closing(ledger(self.folder)) as deletions:
                pending_deletion=bool(deletions.execute('SELECT 1 FROM deleted UNION ALL SELECT 1 FROM deleted_events UNION ALL SELECT 1 FROM rating_actions LIMIT 1').fetchone())
        except (OSError,sqlite3.Error):pending_deletion=True # Report through normal recovery failure handling.
        from .deletion import incomplete_streams
        self.startup_pending=defer_maintenance and bool(pending_deletion or self.one('SELECT 1 FROM storage_jobs LIMIT 1')
                                                       or self.one('SELECT 1 FROM pgn_rebuild LIMIT 1')
                                                       or incomplete_streams(self,include_backlog=True))
        if self.startup_pending:
            from .storage import progress
            progress(self,busy=True,phase='Checking interrupted storage work',error='')
            return
        progress('Reconciling saved games and PGNs')
        try:self.finish_startup()
        except SavingError:return

    def finish_startup(self):
        from .deletion import apply_pending
        apply_pending(self)
        self.recover()
        from .storage import resume as resume_storage
        resume_storage(self)
        self.startup_pending=False
        from .storage import progress
        progress(self,busy=False)

    @contextlib.contextmanager
    def tx(self,*,report_change=True,session_only=False):
        try:
            if session_only and report_change:
                raise ValueError('A session-only write cannot change recorded tournament evidence.')
            self.db.execute('BEGIN IMMEDIATE');before=self.db.total_changes
            yield
            changed=self.db.total_changes!=before
            if changed and report_change:self.db.execute('UPDATE workspace_version SET revision=revision+1 WHERE singleton=1')
            self.db.execute('COMMIT')
            if changed:
                self.revision+=1
                if not session_only:self.data_revision=self.revision
        except (sqlite3.Error,OSError) as e:
            if self.db.in_transaction:self.db.rollback()
            self.failure=f'Saving failed: {e}. Scheduling is stopped; free disk space or repair storage, then retry.'
            raise SavingError(self.failure) from e
        except BaseException:
            if self.db.in_transaction:self.db.rollback()
            raise

    def rows(self,sql,args=()): return [dict(r) for r in self.db.execute(sql,args)]
    def one(self,sql,args=()):
        row=self.db.execute(sql,args).fetchone()
        return dict(row) if row else None

    def execute(self,sql,args=(),*,report_change=True):
        with self.tx(report_change=report_change):self.db.execute(sql,args)

    def save_display(self,body):
        with self.tx(report_change=False,session_only=True):
            self.db.execute("""INSERT INTO preferences VALUES('ui',?) ON CONFLICT(name)
                       DO UPDATE SET body=excluded.body WHERE body<>excluded.body""",(body,))

    def experiment_create(self,*args,**kwargs):
        from .experiments import create
        return create(self,*args,**kwargs)

    def player_call(self,method,*args):
        from .player_store import call
        return call(self,method,*args)

    def experiment_get(self,eid,*args):
        from .experiments import get
        return get(self,eid,*args)

    def experiment_state(self,eid,state):
        from .experiments import state as set_state
        return set_state(self,eid,state)

    def experiment_claim(self,eid):
        from .experiments import claim
        return claim(self,eid)

    def experiment_finish(self,*args):
        from .experiments import finish
        return finish(self,*args)

    def mark_attempt(self,tid,gid,aid,body):
        from .game_finder import mark
        return mark(self,tid,gid,aid,body)

    def game_detail(self,gid):
        g=self.one('SELECT * FROM games WHERE id=?',(gid,))
        if not g:raise ValueError('Game not found')
        g['opening']=json.loads(g['opening'])
        from .knockout import game_label
        settings=self.runtime_tournament(g['tid'])['settings']
        g['competition_label']=game_label(settings,g['round'],g['opening'])
        g['paired']=settings['paired']
        g['attempts']=self.rows('SELECT * FROM attempts WHERE gid=? ORDER BY seq',(gid,))
        for a in g['attempts']:
            review=self.one('SELECT body FROM delay_reviews WHERE aid=?',(a['id'],))
            if review:a['delay_review']=json.loads(review['body'])
            if a['reason'] in ('timeout','hang'):
                from .clock_audit import receipt
                if evidence:=receipt(a):a['clock_audit']=evidence
            from .game_archive import all_moves, find
            record=find(self.db,a['id'])
            bookmark=self.one('SELECT note,created FROM game_marks WHERE tid=? AND aid=?',(g['tid'],a['id']))
            if bookmark:a['bookmark']=bookmark
            a['moves']=list(all_moves(self.db,a['id'],record))
            if record and record.omitted:
                a['diagnostic_lines_omitted']=record.omitted
            from .telemetry import clean
            for move in a['moves']:move['info']=encode(clean(json.loads(move['info']),move['elapsed']))
            from .log_storage import read
            a['logs']=read(self.db,a['id'])
        return g

    def set_state(self,tid,state):
        t=self.runtime_tournament(tid)
        if state=='running' and (t['dependency'] or self.failure):raise ValueError(t['dependency'] or self.failure)
        if state=='running' and t['settings']['format']=='sprt':
            from .sequential import get,diagnostics
            decision=get(self,tid)
            if decision and decision.get('frozen') and not diagnostics(self,tid):raise ValueError('SPRT has reached its recorded stopping boundary. Create a new test to collect further sequential evidence.')
        if state not in ('running','paused','draining'):raise ValueError('Invalid tournament state')
        with self.tx():
            self.db.execute('UPDATE tournaments SET state=?,started_once=max(started_once,?) WHERE id=?',(state,int(state=='running'),tid));self.audit(tid,'state',{'state':state})
            if state!='running' and t['state']=='running':
                from .pace import sample
                sample(self,tid,self.activity_id,time.time(),False)
            if state=='running' and t['note'].startswith('Recovered after restart.'):
                self.db.execute('UPDATE tournaments SET note=? WHERE id=?',(t['note'].replace(' Resume when ready.',''),tid))
            if state=='running' and t['note'].startswith(('No remaining game fits the resource budgets:','Opening history: ')):
                self.db.execute("UPDATE tournaments SET note='' WHERE id=?",(tid,))
                self.db.execute('DELETE FROM opening_blocks WHERE tid=?',(tid,))
            if state=='running' and t['note']:
                from .space_reserve import STOP_NOTE,UNKNOWN_NOTE
                if t['note'] in (STOP_NOTE,UNKNOWN_NOTE):
                    self.db.execute("UPDATE tournaments SET note='' WHERE id=?",(tid,))

    def set_concurrency(self,tid,value,cpu_budget=None):
        if cpu_budget is not None and (type(cpu_budget)is not int or not 0<=cpu_budget<=1024):
            raise ValueError('CPU budget must be a whole number from 0 to 1024.')
        if isinstance(value,bool) or not isinstance(value,int) or value<1:
            raise ValueError('Concurrent games must be a positive whole number')
        t=self.runtime_tournament(tid)
        if t['state'] not in ('paused','running','draining'):
            raise ValueError('Concurrency can only change for an unfinished tournament')
        previous=t['settings']['concurrency']
        old_cpu=t['settings'].get('cpu_budget',0)
        if cpu_budget is None:cpu_budget=old_cpu
        if value!=previous or cpu_budget!=old_cpu:
            with self.tx():
                self.db.execute("UPDATE tournaments SET settings=json_set(settings,'$.concurrency',?,'$.cpu_budget',?),setup_revision=setup_revision+1 WHERE id=?",(value,cpu_budget,tid))
                if t['state']=='running' and self.one('SELECT 1 FROM pace_clock WHERE tid=? AND running=1',(tid,)):
                    from .pace import sample
                    sample(self,tid,self.activity_id,now(),True)
                if old_cpu!=cpu_budget:self.audit(tid,'cpu_budget_changed',dict(before=old_cpu,after=cpu_budget))
                self.audit(tid,'concurrency_changed',{'before':previous,'after':value,'active':self.one("SELECT count(*) n FROM games WHERE tid=? AND state='running' AND invalid=0",(tid,))['n']})
        return {'concurrency':value,'previous':previous,'state':t['state']}

    def optimize_storage(self):
        from .storage import optimize
        return optimize(self)

    def save_storage_settings(self,value):
        from .storage import save_settings
        return save_settings(self,value)

    def pause_for_space(self,live,reading):
        from .space_reserve import drain
        return drain(self,live,reading)

    def retry_saving(self,backup=True):
        from .deletion import apply_pending
        apply_pending(self)
        self.export_pending()
        if backup:self.backup()
        with self.tx():self.audit(None,'saving_rechecked',{})
        self.recover()
        from .experiments import initialize
        initialize(self)
        from .storage import resume as resume_storage
        resume_storage(self)
        self.startup_pending=False
        self.failure=''

    def deletion_preview(self,tid):
        from .deletion import preview
        return preview(self,tid)

    def delete_tournament(self,tid,name,keep_ratings=True):
        from .deletion import delete
        return delete(self,tid,name,keep_ratings)

    def audit(self,tid,action,body): self.db.execute('INSERT INTO audit(tid,created,action,body) VALUES(?,?,?,?)',(tid,now(),action,encode(body)))

    def save_profile(self,profile):
        profile=self.validate_profile(profile)
        with self.tx():
            self.db.execute('INSERT OR REPLACE INTO profiles VALUES(?,?,?)',(profile['id'],profile['name'],encode(profile)))
            from .rating_aliases import renamed
            renamed(self.db,profile)
        return profile

    def validate_profile(self,profile):
        profile=dict(profile);profile.setdefault('id',uid());profile.setdefault('name',Path(profile.get('path','Engine')).stem)
        if not profile.get('path'):raise ValueError('Executable path required')
        for key,default in (('threads',1),('hash',1024)):
            if not isinstance(profile.get(key,default),int) or profile.get(key,default)<1:raise ValueError(key+' must be a positive integer')
        from .engine_options import find_name
        thread_key=find_name(profile.get('options',{}),'Threads')
        if thread_key and int(profile['options'][thread_key])<1:
            raise ValueError('Choose an explicit positive thread count for CPU budgeting; automatic thread counts are not supported.')
        if profile.get('time_control'):TimeControl.parse(profile['time_control'])
        from .move_books import validate
        profile['move_book']=validate(self,profile.get('move_book'))
        return profile

    def bulk_profiles(self,body):
        from .profile_bulk import bulk
        return bulk(self,body)

    def setup_draft(self,body=None):
        from .setup_draft import draft
        return draft(self,body)

    def save_option_discovery(self,pid,original,advertised,identity):
        with self.tx(report_change=False):
            current=self.one('SELECT body FROM profiles WHERE id=?',(pid,))
            if not current or current['body']!=original:raise ValueError('Profiles changed after preview. Review the changes again.')
            p=json.loads(original);p.update(advertised=advertised,identity=identity)
            self.db.execute('UPDATE profiles SET body=? WHERE id=?',(encode(p),pid))
        return {'id':pid,'name':p['name'],'options':len(advertised)}

    def profile_import(self,body):
        from .profile_import import preview,commit
        return preview(self,body) if body.get('preview',True) else commit(self,body)

    def commit_profile_import(self,checked,selected):
        from .profile_import import commit_prepared
        return commit_prepared(self,checked,selected)

    def install_move_book(self,compiled):
        from .move_books import install
        return install(self,compiled)

    def book_candidates(self,bid,position):
        from .move_books import candidates
        return candidates(self,bid,position)

    def remove_move_book(self,bid):
        from .move_books import remove
        return remove(self,bid)

    def profiles(self,search='',offset=0,limit=100):
        return {'total':self.db.execute('SELECT count(*) FROM profiles WHERE name LIKE ?',('%'+search+'%',)).fetchone()[0],
          'library_total':self.db.execute('SELECT count(*) FROM profiles').fetchone()[0],
          'items':[json.loads(r[0]) for r in self.db.execute('SELECT body FROM profiles WHERE name LIKE ? ORDER BY name,id LIMIT ? OFFSET ?',('%'+search+'%',limit,offset))]}

    def delete_profiles(self,ids):
        if not isinstance(ids,list) or not ids or any(not isinstance(pid,str) for pid in ids):raise ValueError('Select engine profiles to delete')
        ids=list(dict.fromkeys(ids))
        with self.tx():
            for pid in ids:
                if not self.one('SELECT id FROM profiles WHERE id=?',(pid,)):raise ValueError('An engine profile no longer exists; refresh the library')
            self.db.executemany('DELETE FROM profiles WHERE id=?',((pid,) for pid in ids))
            self.audit(None,'delete_profiles',{'ids':ids})
        return {'deleted':ids,'count':len(ids)}

    def profile_deletion_preview(self,ids):
        if not isinstance(ids,list) or not ids or any(not isinstance(pid,str) for pid in ids):raise ValueError('Select engine profiles to delete')
        ids=list(dict.fromkeys(ids));args=(encode(ids),)
        clause='FROM profiles WHERE id IN (SELECT value FROM json_each(?))'
        count=self.one('SELECT count(*) n '+clause,args)['n']
        if count!=len(ids):raise ValueError('An engine profile no longer exists; refresh the library')
        return {'count':count,'names':[r['name'] for r in self.rows('SELECT name '+clause+' ORDER BY name,id LIMIT 20',args)]}

    def save_preset(self,*args):
        from .conditions import save_preset
        return save_preset(self,*args)

    def delete_preset(self,*args):
        from .conditions import delete_preset
        return delete_preset(self,*args)

    def save_position(self,*args):
        from .conditions import save_position
        return save_position(self,*args)

    def prepare_tournament(self,profiles,settings,openings=None):
        from .opening_controls import mode
        mode(settings)
        s=DEFAULTS|settings;s.pop('_custom_index',None);s.pop('_opening_catalog',None);TimeControl.parse(s['time_control'])
        # This is a property of the saved event, so restarting an older event
        # cannot silently change the clock partway through its game sample.
        s['staged_opening_moves']=True
        [s.pop(key,None) for key in ('rr_extensions','rr_active_slots','rr_withdrawn_retained','rr_withdrawn_excluded','rr_schedule_total','rr_admission')]  # Internal append history never comes from a new setup.
        from .schedule_order import validate as validate_schedule
        validate_schedule(s)
        from .move_books import validate
        profiles=[dict(p,move_book=validate(self,p.get('move_book'))) for p in profiles]
        if not isinstance(s.get('use_engine_books',True),bool):raise ValueError('Engine move book switch must be true or false')
        if not isinstance(s.get('reuse_engines',False),bool):
            raise ValueError('Process reuse must be true or false')
        if s.get('reuse_engines') and (s['format']!='match' or len(profiles)!=2 or s['ponder'] or
                any(p.get('gpu_group') for p in profiles)):
            raise ValueError('Process reuse requires a two-engine CPU match with pondering off.')
        for k in ('cycles','rounds','concurrency'):
            if not isinstance(s[k],int) or s[k]<1:raise ValueError(k+' must be a positive integer')
        for k in ('startup_timeout','readiness_timeout','hang_timeout','stop_timeout'):
            if not isinstance(s[k],(int,float)) or not math.isfinite(s[k]) or s[k]<=0:raise ValueError(k+' must be finite and positive')
        if s['retry_limit']<0 or s['tolerance']<0 or s['overhead']<0:raise ValueError('Retry/tolerance/overhead cannot be negative')
        for k in ('max_plies','retry_limit','cpu_budget','memory_budget_mb'):
            if not isinstance(s[k],int) or s[k]<0:raise ValueError(k+' must be a non-negative integer')
        if any(not isinstance(v,int) or v<1 for v in s['gpu_limits'].values()):raise ValueError('GPU limits must be positive integer engine-process counts')
        for k in ('resign_plies','draw_plies'):
            if type(s[k]) is not int or s[k]<1:raise ValueError('Adjudication windows must be positive whole numbers of plies.')
        if type(s['draw_after']) is not int or s['draw_after']<0:
            raise ValueError('Minimum draw length must be a non-negative whole number of plies.')
        for k in ('resign_cp','draw_cp'):
            if isinstance(s[k],bool) or not isinstance(s[k],(int,float)) or not math.isfinite(s[k]) or s[k]<0:
                raise ValueError('Adjudication thresholds must be finite, non-negative centipawn values.')
        from .rankings import TIEBREAKS
        if not isinstance(s['tiebreaks'],list) or any(k not in TIEBREAKS for k in s['tiebreaks']):raise ValueError('Unknown standings tiebreak')
        if s['seeding'] not in ('input','random'):raise ValueError('Unknown seeding policy')
        if s['bye_score'] not in (0,.5,1):raise ValueError('Bye score must be 0, 0.5 or 1 per scheduled game')
        if s['knockout_tiebreak'] not in (*TIEBREAKS,'playoff','continuous','manual'):raise ValueError('Unknown knockout tiebreak')
        if s['playoff_fallback'] not in ('seed','manual'):raise ValueError('Unknown playoff fallback')
        if s['ladder_swap'] not in ('adjacent','leap'):raise ValueError('Unknown ladder movement policy')
        for k in ('playoff_limit','playoff_cycles'):
            if not isinstance(s[k],int) or isinstance(s[k],bool) or s[k]<1:raise ValueError(k+' must be a positive integer')
        if not isinstance(s['ladder_distance'],int) or s['ladder_distance']<1 or (s['format']=='ladder' and s['ladder_distance']>=len(profiles)):raise ValueError('Ladder distance must be positive and smaller than the field')
        if s['format']=='sprt':
            sprt_llr([0]*5,**s['sprt'])
            if type(s.get('sprt_candidate',0)) is not int or s.get('sprt_candidate',0) not in (0,1):raise ValueError('Select one of the two engines as the SPRT candidate.')
            s.setdefault('sprt_order','scheduled')
            if s['sprt_order'] not in ('scheduled','completion'):raise ValueError('Unknown SPRT sampling order.')
        for p in profiles:
            if p.get('time_control'):TimeControl.parse(p['time_control'])
        if s['format']=='custom':
            from .custom_matchups import validate
            s['custom_matchups'],_=validate(len(profiles),s.get('custom_matchups'))
            if s.get('opening_policy')=='round':raise ValueError('Custom matchups have no shared rounds. Choose opening pairs or shared cycles.')
        from .knockout import base_pairs
        total=base_pairs(len(profiles),s)*(2 if s['paired'] else 1)
        if total>9223372036854775807:raise ValueError('Schedule exceeds SQLite 64-bit game numbering capacity')
        from .game_archive import AUTO_GAMES, MODES
        mode=s.get('recording_mode','auto')
        if mode=='auto':
            # Existing, already-created tournaments keep their original storage
            # until the operator explicitly converts their workspace.
            if total>=AUTO_GAMES or self.archive_converted:s['recording_mode']='archive'
            else:s.pop('recording_mode',None)
        elif mode not in MODES:
            raise ValueError('Choose a valid game recording mode.')
        from .opening_policy import prepare
        s['openings']=prepare(s,openings or [{'fen':chess.STARTING_FEN,'name':'Initial position'}])
        for o in s['openings']:
            board=chess.Board(o['fen'],chess960=s['chess960'])
            if not board.is_valid():raise ValueError('Invalid opening FEN: '+o['fen'])
        return profiles,s,total

    def create_tournament(self,name,profiles,settings,openings=None,backup=True,output=None):
        prepared=self.prepare_tournament(profiles,settings,openings)
        with self.tx():
            tid=self.insert_tournament(name,prepared)
            from .pgn_output import bind
            bind(self,tid,output)
        if backup:self.backup()
        return self.tournament(tid)

    def insert_tournament(self,name,prepared):
        """Caller owns transaction, so an event and its stage commit together."""
        profiles,s,total=prepared;tid=uid()
        from .opening_catalog import serialize
        self.db.execute('INSERT INTO tournaments(id,name,settings,created,total) VALUES(?,?,?,?,?)',(tid,name,serialize(self.db,tid,s),now(),total))
        self.db.executemany('INSERT INTO participants VALUES(?,?,?)',((tid,i,encode(p)) for i,p in enumerate(profiles)))
        from .rankings import create as create_rankings
        create_rankings(self,tid,s)
        self.db.executemany('INSERT INTO aggregates(tid,a,b) VALUES(?,?,-1)',((tid,i) for i in range(len(profiles))))
        self.audit(tid,'created',{'participants':len(profiles),'total':total})
        return tid

    def tournament_setup(self,tid):
        from .tournament_edit import setup
        return setup(self,tid)

    def rating_center_call(self,method,*args,**kwargs):
        from . import rating_center
        return getattr(rating_center,method)(self,*args,**kwargs)

    def activity_call(self,method,*args):
        from . import activity
        return getattr(activity,method)(self,*args)

    def roster_call(self,method,*args):
        from . import rr_roster
        return getattr(rr_roster,method)(self,*args)

    def pgn_output_configure(self,tid,output):
        from .pgn_output import configure
        return configure(self,tid,output)

    def event_call(self,method,*args,**kwargs):
        from . import events
        return getattr(events,method)(self,*args,**kwargs)

    def queue_call(self,method,*args,**kwargs):
        from . import tournament_queue
        result=getattr(tournament_queue,method)(self,*args,**kwargs)
        if method not in ('summary','page'):tournament_queue.summary(self)
        return result

    def edit_tournament(self,*args,**kwargs):
        from .tournament_edit import edit
        return edit(self,*args,**kwargs)

    def extension_call(self,method,*args):
        from . import tournament_extend
        return getattr(tournament_extend,method)(self,*args)

    def tournament(self,tid):
        t=self.one('SELECT * FROM tournaments WHERE id=?',(tid,))
        if not t:raise ValueError('Tournament not found')
        from .opening_catalog import expand
        t=self._describe_tournament(t)
        t['settings']=expand(self.db,tid,t['settings'])
        return t

    def runtime_tournament(self,tid):
        from .run_settings import tournament
        return tournament(self,tid)

    def _describe_tournament(self,t):
        tid=t['id']
        t['settings']=json.loads(t['settings']);t['participants']=self.db.execute('SELECT count(*) FROM participants WHERE tid=?',(tid,)).fetchone()[0]
        t['slot_count']=t['participants']
        from .rr_roster import standing_slots
        t['active_participants']=len(t['settings'].get('rr_active_slots',range(t['participants'])))
        t['participants']=len(standing_slots(t['settings'],t['slot_count']))
        t['schedule_total']=t['settings'].get('rr_schedule_total',t['total'])
        from .tournament_edit import editable
        t['can_edit']=editable(self,t)
        from .events import membership
        t['event']=membership(self,tid)
        if t['event']:t['can_edit']=False
        t['queue']=self.one('''SELECT q.position,q.finished,q.held,q.priority,c.mode,c.execution_mode,
          CASE WHEN c.execution_mode='parallel' THEN t.state IN ('running','draining') ELSE c.active_tid=q.tid END active
          FROM tournament_queue q CROSS JOIN queue_control c JOIN tournaments t ON t.id=q.tid WHERE q.tid=?''',(tid,))
        return t

    def participant(self,tid,slot):return json.loads(self.db.execute('SELECT profile FROM participants WHERE tid=? AND slot=?',(tid,slot)).fetchone()[0])

    def _opening(self,s,pair_no,round_no=0,cycle=0,assignment=None):
        from .opening_policy import select
        return encode(select(s,pair_no,round_no,cycle,assignment))

    def _insert_pair(self,tid,pair_no,a,b,round_no,s,fixed_colors=False,stage='regular',cycle=0,playoff_stage=None,playoff_time_control=None,opening_assignment=None,schedule_index=None):
        legs=2 if s['paired'] else 1
        if 'openings' not in s:
            from .run_settings import openings
            s=s|{'openings':openings(self,tid)}
        record=json.loads(self._opening(s,pair_no,round_no,cycle,opening_assignment))|{'competition_stage':stage}
        # Scheduling owns these fields; imported opening metadata cannot set clocks.
        record.pop('playoff_stage',None);record.pop('playoff_time_control',None)
        record.pop('supplement',None)
        if playoff_stage is not None:record['playoff_stage']=playoff_stage
        if playoff_time_control is not None:record['playoff_time_control']=playoff_time_control
        opening=encode(record)
        for leg in range(legs):
            w,bk=(a,b) if (leg if legs==2 else 0 if fixed_colors else pair_no%2)==0 else (b,a)
            self.db.execute('INSERT INTO games(id,tid,number,pair_no,leg,a,b,white,black,round,opening,schedule_index) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                (uid(),tid,pair_no*legs+leg,pair_no,leg,a,b,w,bk,round_no,opening,(pair_no if schedule_index is None else schedule_index)*legs+leg))

    def fill_queue(self,tid,window,defer_pairing=False):
        t=self.runtime_tournament(tid);s=t['settings']
        if t['dependency'] or t['state']!='running':return
        from .sequential import frozen
        if s['format']=='sprt' and frozen(self,tid):return
        if s['format'] in ('swiss','knockout','double_elimination','ladder'):
            from .rounds import advance_round
            return advance_round(self,t,window,defer_pairing)
        queued=self.db.execute("SELECT count(*) FROM games WHERE tid=? AND state IN ('pending','running') AND invalid=0",(tid,)).fetchone()[0]
        count=max(0,window-queued);legs=2 if s['paired'] else 1
        end=min(t['schedule_total']//legs,t['cursor']+max(256,(count+legs-1)//legs)) if count else t['cursor']
        if end<=t['cursor']:return
        with self.tx():
            from .schedule_order import canonical
            active=set(s['rr_active_slots']) if 'rr_active_slots' in s else None
            for position in range(t['cursor'],end):
                k=canonical(position,t['slot_count'],s)
                # Admission may already have materialized this pair farther ahead.
                # Both legs are always inserted in one transaction.
                if not self.one('SELECT id FROM games WHERE tid=? AND pair_no=? LIMIT 1',(tid,k)):
                    from .custom_matchups import pair
                    a,b,rep=pair(k,t['slot_count'],s)
                    if active is not None and (a not in active or b not in active):continue
                    self._insert_pair(tid,k,a,b,rep,s,fixed_colors=s['format']=='custom' or bool(s.get('rr_extensions')),schedule_index=position);count-=legs
                if count<=0:
                    end=position+1;break
            self.db.execute('UPDATE tournaments SET cursor=? WHERE id=?',(end,tid))

    from .cpu_pool import coordinated
    @coordinated
    def dispatch(self,tid,used,admission,scan=None,limit=256,dry_run=False,*,reservations=0):
        if reservations:
            if dry_run:raise ValueError('Cannot reserve during a dry run.')
            from .scheduling import dispatch_round_robin
            return dispatch_round_robin(self,tid,used,admission,reservations,scan,limit)
        from .scheduling import dispatch
        return dispatch(self,tid,used,admission,scan,limit,dry_run)

    @coordinated
    def dispatch_match(self,tid,used,admission,count):
        from .scheduling import dispatch_match
        return dispatch_match(self,tid,used,admission,count)

    def claim(self,tid,gid=None):
        with self.tx():
            t=self.one('SELECT t.state,t.dependency,r.body settings FROM tournaments t JOIN run_settings r ON r.tid=t.id WHERE t.id=?',(tid,))
            if not t or t['state']!='running' or t['dependency']:return None
            clause=' AND id=?' if gid is not None else ''
            active=json.loads(t['settings']).get('rr_active_slots')
            if active is not None:
                slots=','.join(str(int(v)) for v in active) or 'NULL'
                clause+=f' AND white IN ({slots}) AND black IN ({slots})'
            from .sequential import frozen
            if frozen(self,tid):clause+=" AND mode='diagnostic'"
            g=self.one("SELECT * FROM games WHERE tid=? AND state='pending' AND invalid=0"+clause+' ORDER BY schedule_index,number LIMIT 1',(tid,gid) if gid is not None else (tid,))
            if not g:return None
            return self._claim_row(g,json.loads(g['opening']))

    def restore_opening_history(self,entries):
        from .opening_history import restore
        return restore(self,entries)

    def opening_decision(self,tid,body,spares=None):
        from .opening_controls import change
        return change(self,tid,body,spares)

    def opening_preflight(self,tid,body):
        from .opening_controls import preflight
        return preflight(self,tid,body)

    def opening_history_status(self):
        from .opening_history import summary
        return summary(self)

    def _claim_row(self,g,opening,initial=None):
        from .opening_history import reserve
        selected=reserve(self,g,opening)
        if initial is not None and selected!=opening:
            from .openings import tournament_clocks
            settings=self.runtime_tournament(g['tid'])['settings']
            clocks=tournament_clocks(settings,selected,self.participant(g['tid'],g['white']),
                                      self.participant(g['tid'],g['black']))
            initial=encode({side:clocks[color].snapshot()|{'elapsed':0}
                            for side,color in (('white',chess.WHITE),('black',chess.BLACK))})
        opening=selected
        # A short game can start and finish entirely between activity ticks.
        # Start at the first dispatch after idle, within the existing claim tx.
        if not self.db.execute('SELECT 1 FROM pace_clock WHERE tid=? AND session=? AND running=1',
                               (g['tid'],self.activity_id)).fetchone():
            from .pace import sample
            sample(self,g['tid'],self.activity_id,now(),True)
        aid=uid()
        seq=self.db.execute('SELECT coalesce(max(seq),0)+1 FROM attempts WHERE gid=?',(g['id'],)).fetchone()[0]
        if initial is None:
            self.db.execute('INSERT INTO attempts(id,gid,seq,mode,started) VALUES(?,?,?,?,?)',(aid,g['id'],seq,g['mode'],now()))
        else:
            self.db.execute('INSERT INTO attempts(id,gid,seq,mode,started,clocks) VALUES(?,?,?,?,?,?)',
                            (aid,g['id'],seq,g['mode'],now(),initial))
        self.db.execute("UPDATE games SET state='running' WHERE id=?",(g['id'],))
        turn=getattr(self,'cpu_turn',None)
        if turn:
            t=self.runtime_tournament(g['tid'])
            g['cpu_assignment']=turn.claim(aid,self.participant(g['tid'],g['white']),
                self.participant(g['tid'],g['black']),t['settings']['ponder'],t['name'],g['number']+1)
        return g|{'aid':aid,'seq':seq,'opening':opening}

    def release_cpus(self,aid):
        self.cpu_pool.release(aid)

    def cpu_estimate(self,tid):
        from .resources import recommend
        t=self.runtime_tournament(tid)
        active=set(t['settings'].get('rr_active_slots',range(t['slot_count'])))
        items=[json.loads(p)for slot,p in self.db.execute(
            'SELECT slot,profile FROM participants WHERE tid=?',(tid,))if slot in active]
        return recommend(items,t['settings']).get('worst_pair_threads',1)

    def apply_round_plan(self,plan):
        from .rounds import apply_plan
        return apply_plan(self,plan)

    def pairing_context(self,tid):
        from .rounds import context
        return context(self,self.tournament(tid),True)

    def manual_pairings(self,*args):
        from .rounds import manual_round
        return manual_round(self,*args)

    def manual_tiebreak(self,*args):
        from .rounds import manual_winner
        return manual_winner(self,*args)

    def move(self,aid,ply,uci,san,fen,elapsed,clocks,info):
        with self.tx():
            self.db.execute('INSERT INTO moves VALUES(?,?,?,?,?,?,?,?)',(aid,ply,uci,san,fen,elapsed,encode(clocks),encode(info)))
            self.db.execute('UPDATE attempts SET clocks=? WHERE id=?',(encode(clocks),aid))

    def move_batch(self,items):
        # Group concurrent games into a single durable fsync. Every caller waits
        # for the batch commit before its next engine search is allowed to begin.
        with self.tx():
            for aid,ply,uci,san,fen,elapsed,clocks,info,lines in items:
                self.db.execute('INSERT INTO moves VALUES(?,?,?,?,?,?,?,?)',(aid,ply,uci,san,fen,elapsed,encode(clocks),encode(info)))
                self.db.execute('UPDATE attempts SET clocks=? WHERE id=?',(encode(clocks),aid))
                from .log_storage import append
                append(self,aid,lines)

    def log(self,aid,lines):
        if not lines:return
        with self.tx():
            from .log_storage import append
            append(self,aid,lines)

    def record_engine_evidence(self,aid,side,body,started=None,ended=None,sid=None):
        from .runtime_evidence import write_engine
        write_engine(self,aid,side,body,started,ended,sid)

    def evidence_batch(self,items):
        from .runtime_evidence import write_engines
        write_engines(self,items)

    def starting_clocks_batch(self,items):
        with self.tx():
            self.db.executemany('UPDATE attempts SET clocks=? WHERE id=? AND ended IS NULL',
                                ((encode(clocks),aid) for aid,clocks in items))

    def _pair_bucket(self,tid,pair_no):
        rows=self.rows('SELECT g.*,a.result FROM games g LEFT JOIN attempts a ON a.id=g.official WHERE g.tid=? AND g.pair_no=? AND g.invalid=0 ORDER BY leg',(tid,pair_no))
        if len(rows)!=2 or any(r['result'] not in ('1-0','0-1','1/2-1/2') for r in rows):return None
        g=rows[0];score=0
        for r in rows:
            white={'1-0':1,'0-1':0,'1/2-1/2':.5}[r['result']]
            score+=white if r['white']==r['a'] else 1-white
        return g['a'],g['b'],round(score*2)

    def _pair_delta(self,tid,pair_no,delta):
        bucket=self._pair_bucket(tid,pair_no)
        if not bucket:return
        a,b,k=bucket
        for x,y,j in (((a,b,k),) if a==b else ((a,b,k),(b,a,4-k))):
            for opponent in (y,-1):
                self.db.execute('INSERT OR IGNORE INTO aggregates(tid,a,b) VALUES(?,?,?)',(tid,x,opponent))
                self.db.execute(f'UPDATE aggregates SET p{j}=p{j}+? WHERE tid=? AND a=? AND b=?',(delta,tid,x,opponent))

    def _result_delta(self,g,result,delta):
        if result not in ('1-0','0-1','1/2-1/2'):return
        from .rankings import result_delta
        result_delta(self,g,result,delta)
        sides=((g['white'],g['black'],'1-0'),) if g['white']==g['black'] else ((g['white'],g['black'],'1-0'),(g['black'],g['white'],'0-1'))
        for a,b,win in sides:
            column='d' if result=='1/2-1/2' else 'w' if result==win else 'l'
            for opponent in (b,-1):
                self.db.execute('INSERT OR IGNORE INTO aggregates(tid,a,b) VALUES(?,?,?)',(g['tid'],a,opponent))
                self.db.execute(f'UPDATE aggregates SET {column}={column}+? WHERE tid=? AND a=? AND b=?',(delta,g['tid'],a,opponent))

    def _set_official(self,g,aid):
        self.db.execute('INSERT INTO report_revisions VALUES(?,1) ON CONFLICT(tid) DO UPDATE SET revision=revision+1',(g['tid'],))
        self._pair_delta(g['tid'],g['pair_no'],-1)
        if g['official']:
            old=self.one('SELECT result,reason,mode FROM attempts WHERE id=?',(g['official'],));self._result_delta(g,old['result'],-1)
            from .reliability import delta
            delta(self,g,old,official=-1)
        self.db.execute('UPDATE games SET official=? WHERE id=?',(aid,g['id']))
        if aid:
            result=self.db.execute('SELECT result FROM attempts WHERE id=?',(aid,)).fetchone()[0];self._result_delta(g,result,1)
            from .reliability import delta
            delta(self,g,self.one('SELECT result,reason,mode FROM attempts WHERE id=?',(aid,)),official=1)
        self._pair_delta(g['tid'],g['pair_no'],1)
        from .rating_center import sync
        sync(self,g,aid)

    def finish_batch(self,items):
        """Commit final clocks, transcript, official result and evidence together."""
        from .log_storage import append
        from .game_archive import sync_files
        touched=set()
        committed=[]
        with self.tx():
            for aid,result,reason,detail,identity,clocks,logs,*extra in items:
                changed=self.db.execute('UPDATE attempts SET clocks=? WHERE id=? AND ended IS NULL',
                                        (encode(clocks),aid)).rowcount
                if changed:
                    for lines in logs:
                        append(self,aid,lines)
                    self.finish(aid,result,reason,detail,identity,_batch=touched)
                    if extra and extra[0]:
                        self.db.execute('''INSERT INTO delay_reviews
                            SELECT a.id,g.tid,a.ended,a.reason IN ('timeout','hang'),?
                            FROM attempts a JOIN games g ON g.id=a.gid WHERE a.id=?''',(encode(extra[0]),aid))
                committed.append(self.one('''SELECT a.result,a.reason,a.detail,a.ended,g.official
                    FROM attempts a JOIN games g ON g.id=a.gid WHERE a.id=?''',(aid,)))
            # No pointer is ever committed before all corresponding bytes.
            sync_files(touched)
        self.export_pending()
        return committed

    def finish(self,aid,result,reason,detail='',identity=None,*,_batch=None):
        attempt=self.one('SELECT * FROM attempts WHERE id=?',(aid,))
        if not attempt or attempt['ended'] is not None:return
        if attempt['adjudication']:
            decision=json.loads(attempt['adjudication'])
            result=decision['result'];reason='manual_adjudication';detail=decision['note']
        g=self.one('SELECT * FROM games WHERE id=?',(attempt['gid'],));t=self.runtime_tournament(g['tid']);s=t['settings']
        if result not in ('1-0','0-1','1/2-1/2','*'):raise ValueError('Invalid result')
        policy=s.get('recording_mode','archive' if self.archive_converted else 'classic')
        if _batch is not None and not self.db.in_transaction:
            raise RuntimeError('Batch results require an active transaction')
        with (self.tx() if _batch is None else contextlib.nullcontext()):
            if policy=='classic':
                from .log_storage import pack_attempt
                pack_attempt(self.db,aid)
            self.db.execute('UPDATE attempts SET ended=?,result=?,reason=?,detail=?,identity=? WHERE id=?',(now(),result,reason,detail,encode(identity or {}),aid))
            from .reliability import delta
            delta(self,g,{'result':result,'reason':reason,'mode':attempt['mode']},attempts=1)
            if attempt['mode']!='diagnostic' and result!='*' and not g['invalid']:self._set_official(g,aid)
            self.db.execute("UPDATE games SET state='completed' WHERE id=?",(g['id'],))
            if reason=='interrupted' and not g['invalid']:self.db.execute("UPDATE games SET state='pending' WHERE id=?",(g['id'],))
            if reason in s['retry_reasons'] and reason not in ('interrupted','manual_adjudication') and attempt['mode']!='diagnostic' and not g['invalid']:
                retry_count=self.db.execute("SELECT count(*) FROM attempts WHERE gid=? AND mode='automatic'",(g['id'],)).fetchone()[0]
                if retry_count<s['retry_limit']:self.db.execute("UPDATE games SET state='pending',mode='automatic' WHERE id=?",(g['id'],))
            if attempt['mode']!='diagnostic' and not g['invalid']:
                from .sequential import observe
                observe(self,t,g)
            self.audit(g['tid'],'attempt_finished',{'game':g['id'],'attempt':aid,'result':result,'reason':reason,'mode':attempt['mode']})
            pgn=self.pgn(aid)
            if policy!='classic':
                from .game_archive import seal
                seal(self,g,attempt,pgn,reason,result,policy,_batch)
                pgn=None  # Stored exactly, in the same attempt's checked record.
            self.db.execute('INSERT INTO outbox(aid,stream,pgn) VALUES(?,?,?)',(aid,'interrupted' if result=='*' else 'games',pgn))

    def pgn(self,aid):
        from .pgn_format import render_attempt
        return render_attempt(self.db,aid,export_options={'preset':'testing','style':'compact',
            'perspective':'engine','annotations':None,'book_comments':'boundary'})

    def request_adjudication(self,*args):
        from .adjudication import request
        return request(self,*args)

    def engine_failures(self,*args):
        from .reliability import page
        return page(self,*args)

    def export_pending(self,*,reconcile=False):
        """Crash-safe append: truncate to committed offset, fsync bytes, commit cursor.

        A crash after fsync but before cursor commit is safely replayed. Outbox
        and cursor live in the same database as results, never guessed from PGN.
        """
        try:
            from .deletion import mark_missing,rebuild_pgn
            from .game_archive import pgn_text,RecordStreams
            if reconcile:mark_missing(self)
            rebuild_pgn(self)
            for stream in ('games','interrupted'):
                e=self.one('SELECT * FROM exports WHERE stream=?',(stream,)) or {'last_id':0,'offset':0}
                path=self.folder/(stream+'.pgn')
                if e['offset'] and (not path.exists() or path.stat().st_size<e['offset']):
                    # Same guarantee if a live workspace loses its PGN.
                    with self.tx():
                        self.db.execute('INSERT OR IGNORE INTO pgn_rebuild VALUES(?)',(stream,))
                    rebuild_pgn(self)
                    continue
                rows=self.rows('SELECT * FROM outbox WHERE stream=? AND id>? ORDER BY id LIMIT 64',(stream,e['last_id']))
                if not rows and path.exists() and path.stat().st_size==e['offset']:continue
                with open(path,'r+b' if path.exists() else 'x+b') as f,RecordStreams(self.db) as cache:
                    f.truncate(e['offset']);f.seek(e['offset'])
                    for row in rows:f.write(pgn_text(self.db,row['aid'],row['pgn'],cache).encode('utf-8'))
                    f.flush();os.fsync(f.fileno());offset=f.tell()
                with self.tx():self.db.execute('INSERT OR REPLACE INTO exports VALUES(?,?,?)',(stream,rows[-1]['id'] if rows else e['last_id'],offset))
        except (OSError,sqlite3.Error) as exc:
            self.failure=f'PGN saving failed: {exc}. Results remain committed in the database. Scheduling stopped.'
            raise SavingError(self.failure) from exc

    def export_official(self,tid,style='compact',perspective='engine',annotations=None,*,export_options=None):
        # Compatibility helper for small callers. Downloads use a separate,
        # bounded WAL-snapshot reader, without work on the game writer thread.
        from .pgn_export import OfficialPgnReader
        reader=OfficialPgnReader(self.path,tid,style,perspective,annotations,export_options=export_options)
        try:
            parts=[]
            while chunk:=reader.chunk():parts.append(chunk.decode('utf-8'))
            return ''.join(parts)
        finally:reader.close()

    def recover(self):
        running=self.rows('SELECT a.id FROM attempts a JOIN games g ON a.gid=g.id WHERE a.ended IS NULL')
        for a in running:self.finish(a['id'],'*','interrupted','Worker/application terminated; restart from the recorded opening')
        with self.tx():
            self.db.execute("UPDATE run_sessions SET state='interrupted' WHERE ended IS NULL AND state='running'")
            self.db.execute("UPDATE tournaments SET state='paused',note='Recovered after restart. Completed results retained; unfinished attempts archived. Resume when ready.' WHERE state IN ('running','draining')")
            from .tournament_queue import recover
            recover(self)
            from .events import recovery
            recovery(self)
        self.export_pending(reconcile=True)

    def requeue(self,tid,ids=None,reason=None,mode='diagnostic',invalidate=False):
        if mode not in ('diagnostic','replacement'):raise ValueError('Select diagnostic or replacement replay')
        t=self.runtime_tournament(tid)
        if t.get('event',{} ) and t['event']['event_state']=='running':raise ValueError('Pause and drain the whole event before changing attempts.')
        if t['state'] in ('running','draining'):raise ValueError('Pause and drain this tournament before changing attempts')
        from .replay_selection import selected
        with selected(self,t,ids,reason) as games:
            if not games:return {'queued':0}
            return self._apply_replays(t,games,mode,invalidate)

    def _apply_replays(self,t,games,mode,invalidate):
        tid=t['id']
        from .dependencies import effects,invalidate_playoffs,update_total
        effect=effects(self,tid,games) if t['settings']['format'] in ('swiss','knockout','double_elimination','ladder') and mode=='replacement' else None
        dependent=effect is not None and bool(effect['later_rounds'] or effect['playoffs'])
        from .events import replacement
        event_dependent=replacement(self,tid,invalidate) if mode=='replacement' else False
        if event_dependent:
            return {'queued':0,'dependency':True,'message':'Replacing this result changes event qualification. Archive all later stages and recalculate advancement after replay? All original games and attempts remain available.'}
        if dependent and not invalidate:
            return {'queued':0,'dependency':True,'effects':effect,'message':f'Replacement affects {len(effect["later_rounds"])} later round(s) and {len(effect["playoffs"])} playoff sequence(s). Explicitly invalidate these dependencies before replaying. Every previous attempt and pairing decision remains archived.'}
        with self.tx():
            if mode=='replacement':replacement(self,tid,invalidate,apply=True)
            if dependent:
                from .replay_selection import affected_games
                first_round=effect['first_round']
                for g in affected_games(self,tid,'round>?',(first_round,)):
                    if g['official']:self._set_official(g,None)
                    self.db.execute("UPDATE games SET invalid=1,state='invalidated' WHERE id=?",(g['id'],))
                from .rankings import reverse_round_byes
                reverse_round_byes(self,tid,first_round,t['settings'])
                self.db.execute('DELETE FROM round_state WHERE tid=? AND round>?',(tid,first_round))
                self.db.execute("UPDATE tournaments SET round=?,dependency='',note='Later rounds invalidated explicitly; replay results will regenerate pairings.' WHERE id=?",(first_round,tid))
            if effect:
                invalidate_playoffs(self,tid,effect)
                update_total(self,tid)
            if mode=='replacement' and t['settings']['format']=='sprt':
                from .sequential import invalidate
                invalidate(self,tid)
                self.db.execute('UPDATE tournaments SET note=? WHERE id=?',('SPRT inference invalidated by manual replacement. Standings remain current; use a new test for sequential inference.',tid))
            queued=games.queue(mode)
            self.db.execute("UPDATE tournaments SET state='paused' WHERE id=?",(tid,))
            self.audit(tid,'requeue',{'count':queued,'mode':mode,'invalidated_dependencies':effect if dependent else None})
        return {'queued':queued}

    def save_rating_anchor(self,tid,slot,rating):
        if not isinstance(slot,int) or isinstance(slot,bool) or not self.one('SELECT slot FROM participants WHERE tid=? AND slot=?',(tid,slot)):
            raise ValueError('Select a tournament participant as the reference')
        if not isinstance(rating,(int,float)) or isinstance(rating,bool) or not math.isfinite(rating):raise ValueError('Reference rating must be finite')
        with self.tx():
            self.db.execute('INSERT OR REPLACE INTO rating_anchors VALUES(?,?,?)',(tid,slot,rating))
            self.audit(tid,'rating_anchor',{'slot':slot,'rating':rating})
        return {'slot':slot,'rating':rating}

    def snapshot(self,tid,offset=0,limit=100,sort='rank',direction='asc',confidence=95,method='normal',*,compact=False):
        t=self.runtime_tournament(tid) if compact else self.tournament(tid)
        paired=t['settings']['paired']
        from .standings import page
        competition=None
        if t['settings']['format'] in ('knockout','double_elimination'):
            from .knockout_results import read,public
            competition=read(self,tid,t['settings']);t['knockout']=public(competition,full=limit>=t['participants'])
        t['standings']=page(self,tid,t['settings'],offset,limit,sort,direction,confidence,method,competition)
        t['standings_sort']={'key':sort,'direction':direction};t['confidence']=float(confidence)
        t['counts']={r['state']:r['n'] for r in self.rows('SELECT state,sum(n) n FROM game_counts WHERE tid=? AND invalid=0 GROUP BY state HAVING sum(n)>0',(tid,))}
        t['official_games']=self.db.execute('SELECT coalesce(sum(n),0) FROM game_counts WHERE tid=? AND invalid=0 AND has_official=1',(tid,)).fetchone()[0]
        t['complete_pairs']=self.db.execute('SELECT coalesce(sum(p0+p1+p2+p3+p4),0) FROM aggregates WHERE tid=? AND b=-1',(tid,)).fetchone()[0]//(1 if t['settings']['format']=='self_play' else 2) if paired else 0
        t['revision']=self.revision;t['saving_error']=self.failure;t['warning']=self.warning
        if compact:
            from .live_summary import overview
            overview(self,t)
        if t['settings']['format']=='sprt':
            from .sequential import get,presentation
            candidate=t['settings'].get('sprt_candidate',0)
            r=self.one('SELECT * FROM aggregates WHERE tid=? AND a=? AND b=?',(tid,candidate,1-candidate))
            bins=[r[f'p{i}'] for i in range(5)] if r and paired else [r['l'],r['d'],r['w']] if r else [0]*(5 if paired else 3)
            t['sprt']=get(self,tid) or sprt_llr([0]*(5 if paired else 3),**t['settings']['sprt'])
            t['sprt_descriptive']=sprt_llr(bins,**t['settings']['sprt'])
            t['sprt_status']=presentation(self,t,t['sprt'])
        return t

    def h2h(self,tid,slot):
        paired=self.runtime_tournament(tid)['settings']['paired']
        results=[{'opponent':r['b'],'name':self.participant(tid,r['b'])['name'],**summarize(r['w'],r['d'],r['l'],[r[f'p{i}'] for i in range(5)] if paired else None)} for r in self.rows('SELECT * FROM aggregates WHERE tid=? AND a=? AND b>=0',(tid,slot))]
        for r in results:
            if r['opponent']==slot:r.update(elo=None,ci95=None,ci95_conservative=None,los=None,model='Self-play, White perspective; no between-engine inference')
        return results

    def h2h_page(self,tid,slot,offset=0,search='',confidence=95):
        if offset<0:raise ValueError('Invalid head-to-head page')
        selected=self.one("SELECT slot,json_extract(profile,'$.name') name FROM participants WHERE tid=? AND slot=?",(tid,slot))
        if not selected:raise ValueError('Tournament participant not found')
        paired=self.one("SELECT json_extract(body,'$.paired') paired FROM run_settings WHERE tid=?",(tid,))['paired']
        clause="FROM aggregates a JOIN participants p ON p.tid=a.tid AND p.slot=a.b WHERE a.tid=? AND a.a=? AND a.b>=0 AND a.w+a.d+a.l>0 AND json_extract(p.profile,'$.name') LIKE ?"
        args=(tid,slot,'%'+search+'%');total=self.one('SELECT count(*) n '+clause,args)['n']
        records=self.rows("SELECT a.*,json_extract(p.profile,'$.name') name "+clause+' ORDER BY a.b LIMIT 50 OFFSET ?',(*args,offset));items=[]
        for r in records:
            values=summarize(r['w'],r['d'],r['l'],[r[f'p{i}'] for i in range(5)] if paired else None,confidence)
            if r['b']==slot:values.update(elo=None,ci=None,ci_conservative=None,ci95=None,ci95_conservative=None,los=None,model='Self-play, White perspective; no between-engine inference')
            items.append({'opponent':r['b'],'name':r['name'],**values})
        return {'total':total,'items':items,'offset':offset,'selected':selected}

    def games(self,tid,reason='',offset=0,limit=100):
        from .history import game_page
        return game_page(self.db,tid,reason,offset,limit)

    def backup(self,force=True):
        # This method owns its connections and can run outside the writer actor.
        # A pinned WAL snapshot keeps the copy consistent while moves commit.
        with self.backup_lock:
            revision=self.revision
            if not force and self.backup_file and self.backup_revision>=self.data_revision:
                try:
                    st=self.backup_file.stat()
                    from .archive_recovery import current_backup_valid
                    if (st.st_size,st.st_mtime_ns)==self.backup_signature and current_backup_valid(self.backup_file):
                        from . import session_backup
                        if self.backup_revision==revision and session_backup.current(self.backup_file,self.backup_state.get('session_sha256')):
                            self._backup_progress(phase='ready',percent=None,unchanged=True)
                            return False
                        if self._backup_session(revision):return True
                except (OSError,sqlite3.Error):
                    # A full snapshot remains the safe fallback. In particular,
                    # no game failure is hidden if the disk really is full.
                    pass
            self._backup_snapshot()
            return True

    def _backup_session(self,revision):
        from .session_backup import publish
        from .archive_recovery import snapshot_size
        from .storage import snapshots
        started=time.monotonic()
        self._backup_progress(phase='saving activity',percent=None,started_at=now())
        state=publish(self.backup_file,self.path)
        if state is None:return False
        size=snapshot_size(self.backup_file)
        stat=self.backup_file.stat()
        if (stat.st_size,stat.st_mtime_ns)!=self.backup_signature:return False
        files=snapshots(self.folder)
        self.backup_revision=revision
        self._backup_progress(phase='ready',percent=None,unchanged=False,session_only=True,
                              duration_seconds=time.monotonic()-started,completed_at=now(),
                              size_bytes=size,backup_count=len(files),total_bytes=sum(snapshot_size(p) for p in files),
                              history_copied_bytes=0,history_reused_bytes=size-stat.st_size-state['session_bytes'],**state)
        return True

    def _backup_progress(self,**values):
        self.backup_state=self.backup_state|values
        if self.progress_callback:
            try:self.progress_callback(dict(self.backup_state))
            except (OSError,ValueError):pass  # Progress output never controls durability.

    def _backup_snapshot(self):
        started=time.monotonic();revision=self.revision
        self._backup_progress(phase='copying',percent=0,unchanged=False,started_at=now())
        try:
            directory=self.folder/'backups';directory.mkdir(exist_ok=True)
            from .archive_recovery import backup_records, published, snapshot_size, validate_folder
            validate_folder(directory)
            choices=[directory/f'recovery-{i}.sqlite3' for i in range(self.storage_settings['backup_copies'])]
            target=min(choices,key=lambda p:p.stat().st_mtime_ns if p.exists() else 0);temporary=directory/'backup.tmp'
            # A killed process may leave a partial SQLite image here. It is not
            # a verified backup; start a fresh copy without touching the ring.
            from .deletion import discard_temporary
            discard_temporary(temporary)
            source=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=30)
            try:
                source.execute('BEGIN');source.execute('SELECT count(*) FROM sqlite_master').fetchone()
                dest=sqlite3.connect(temporary)
                try:
                    last_progress=0.
                    def progress(status,remaining,total):
                        nonlocal last_progress
                        current=time.monotonic()
                        if current-last_progress>=.25 or remaining==0:
                            self._backup_progress(phase='copying',percent=round(100*(total-remaining)/total,1) if total else 100)
                            last_progress=current
                    source.backup(dest,pages=256,progress=progress)
                    # Release the pinned WAL view before checking indexes and
                    # copying history. The private index pins exact file lengths.
                    source.rollback()
                    from .session_backup import install_stamp,discard
                    dest.execute('PRAGMA journal_mode=DELETE')
                    install_stamp(dest)
                    history,copied,reused=backup_records(self,dest,target)
                    self._backup_progress(phase='verifying',percent=None)
                    # The small default pager cache thrashes on the index-to-
                    # table walk of a full integrity check. This bounded cache
                    # belongs only to the private verification connection and
                    # is released before the new generation is published.
                    from .storage import verification_cache
                    verification_cache(dest)
                    if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise OSError('Backup integrity check failed')
                finally:dest.close()
            finally:source.close()
            self._backup_progress(phase='flushing',percent=None)
            with open(temporary,'r+b') as f:f.flush();os.fsync(f.fileno())
            os.replace(temporary,target)
            discard(target)
            published(target,history)
            from .storage import prune,snapshots
            prune(self)
            stat=target.stat();self.backup_file=target;self.backup_signature=(stat.st_size,stat.st_mtime_ns)
            self.backup_revision=revision
            files=[snapshot_size(p) for p in snapshots(self.folder)]
            duration=time.monotonic()-started
            completed_at=now()
            self._backup_progress(phase='ready',percent=None,completed_at=completed_at,full_completed_at=completed_at,duration_seconds=duration,
                                  full_duration_seconds=duration,
                                  session_only=False,session_sha256=None,session_bytes=0,
                                  size_bytes=stat.st_size+copied+reused,backup_count=len(files),total_bytes=sum(files),
                                  history_copied_bytes=copied,history_reused_bytes=reused,archive_files=len(history))
        except (OSError,sqlite3.Error) as e:
            self._backup_progress(phase='error',percent=None,error=str(e))
            self.failure=f'Backup saving failed: {e}. Scheduling stopped.';raise SavingError(self.failure) from e

    def _restore(self,startup_progress=None):
        from .archive_recovery import prepare_restore
        candidates=sorted((self.folder/'backups').glob('recovery-*.sqlite3'),key=lambda p:p.stat().st_mtime,reverse=True)
        for candidate in candidates:
            try:
                with contextlib.closing(sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True)) as check:
                    from .storage import verification_cache
                    verification_cache(check)
                    if check.execute('PRAGMA integrity_check').fetchone()[0]!='ok':continue
                    prepare_restore(check,candidate,self.path,getattr(startup_progress,'restore',None))
                # Never move the injured original out of the way until a replacement
                # has actually been written and flushed (including on disk-full).
                replacement=self.path.with_suffix('.restore.tmp')
                from .deletion import discard_temporary
                discard_temporary(replacement)
                with candidate.open('rb') as src,replacement.open('xb') as dest:
                    shutil.copyfileobj(src,dest,length=1024*1024)
                    dest.flush();os.fsync(dest.fileno())
                from .session_backup import restore
                detail=restore(candidate,replacement)
                stamp=str(time.time_ns())
                for suffix in ('','-wal','-shm'):
                    path=Path(str(self.path)+suffix)
                    if path.exists():os.replace(path,self.folder/(path.name+'.damaged-'+stamp))
                os.replace(replacement,self.path)
                from .report_cache import clear
                clear(self.folder)
                self.warning=f'Restored verified backup {candidate.name} from {time.ctime(candidate.stat().st_mtime)} after database corruption. Damaged files retained. Results newer than this backup may be unavailable; inspect before resuming.'+detail
                return
            except (OSError,sqlite3.Error):continue
        raise SavingError('Database damaged and no verified backup available. Original files preserved; recovery requires repair, not tournament reset.')

    def close(self):
        current_backup=self.backup_revision==self.revision
        if current_backup and self.backup_file:
            try:
                stat=self.backup_file.stat()
                current_backup=(stat.st_size,stat.st_mtime_ns)==self.backup_signature
            except OSError:current_backup=False
        self.schema_version=self.db.execute('PRAGMA schema_version').fetchone()[0]
        self.db.close()
        from .clean_shutdown import save
        try:save(self,current_backup)
        except OSError:pass # Optional acceleration never prevents releasing the writer lock.
        if os.name=='nt':
            import msvcrt
            self.lock.seek(0);msvcrt.locking(self.lock.fileno(),msvcrt.LK_UNLCK,1)
        self.lock.close()
