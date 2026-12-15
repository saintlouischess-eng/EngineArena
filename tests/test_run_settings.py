"""Performance changes must not change pairings, settings, or failure classifications."""
from contextlib import closing
import json
import sqlite3

import chess
import pytest

from arena.history import game_page, issues
from arena.models import FAILURES
from arena.run_settings import openings, MAX_POOLS
from arena.standings import read_snapshot
from arena.store import Store
from arena.storage import inventory


def tournament(store, number=0, *, order='sequential', length=10):
    choices=[{'fen':chess.STARTING_FEN,'name':f'{number} variation {i}'} for i in range(length)]
    return store.create_tournament('Pulse', [{'name':'A'},{'name':'B'}],
        {'cycles':length,'opening_order':order},choices,backup=False)


@pytest.mark.parametrize('order',['sequential','random','shuffle'])
def test_runtime_matches_authoritative_conditions_but_does_not_pin_pool(tmp_path,order):
    with closing(Store(tmp_path)) as st:
        t=tournament(st,order=order,length=500)
        tid=t['id']
        st.set_state(tid,'running')
        st.fill_queue(tid,32)
        full=st.tournament(tid)
        lite=st.runtime_tournament(tid)
        assert lite.pop('opening_count')==len(full['settings'].pop('openings'))==500
        assert lite==full
        assert 'openings' not in lite['settings']
        lite['settings']['cycles']=1
        assert st.runtime_tournament(tid)['settings']['cycles']==500
        from arena.opening_policy import select
        for row in st.rows('SELECT opening,pair_no FROM games'):
            assert json.loads(row['opening'])==select(t['settings'],row['pair_no'],0)|{'competition_stage':'regular'}
        assert read_snapshot(st.path,tid,compact=True)['opening_count']==500


def test_opening_cache_invalidation_sql_rollback_and_eviction(tmp_path):
    with closing(Store(tmp_path)) as st:
        t=tournament(st);tid=t['id']
        a=openings(st,tid)
        assert openings(st,tid) is a
        changed=t['settings']|{'openings':[{'fen':chess.STARTING_FEN,'name':'Another suite'}]}
        with pytest.raises(RuntimeError),st.tx():
            st.db.execute('UPDATE tournaments SET settings=? WHERE id=?',(json.dumps(changed),tid))
            assert openings(st,tid)==changed['openings']
            assert st.runtime_tournament(tid)['opening_count']==1
            raise RuntimeError('Simulated failed edit')
        assert openings(st,tid)==a
        st.execute('UPDATE tournaments SET settings=? WHERE id=?',(json.dumps(changed),tid))
        assert st.runtime_tournament(tid)['opening_count']==1
        assert openings(st,tid)==changed['openings']
        for j in range(MAX_POOLS+1):
            openings(st,tournament(st,j+1)['id'])
        assert len(st._opening_pools)<=MAX_POOLS and tid not in st._opening_pools
        st.delete_tournament(tid,'Pulse')
        assert st.one('SELECT 1 FROM run_settings WHERE tid=?',(tid,)) is None


def test_issue_filter_uses_exception_index_and_paginates_in_number_order(tmp_path):
    with closing(Store(tmp_path)) as st:
        tid=tournament(st,length=30)['id']
        st.set_state(tid,'running');st.fill_queue(tid,60)
        first=None
        for i in range(60):
            g=st.claim(tid)
            if i==2:
                st.finish(g['aid'],'*','interrupted')
                g=st.claim(tid)
                st.finish(g['aid'],'*','interrupted')
                g=st.claim(tid)
            if not first:first=g
            st.finish(g['aid'],'1-0','timeout' if i%3==0 else 'checkmate')
        st.set_state(tid,'paused')
        st.requeue(tid,[first['id']],mode='replacement')
        st.set_state(tid,'running')
        g=st.claim(tid)
        st.finish(g['aid'],'0-1','checkmate')
        sql,args=issues('failed',tid)
        plan=' '.join(r[3] for r in st.db.execute('EXPLAIN QUERY PLAN '+sql,args))
        assert 'attempts_issues' in plan and 'SCAN g ' not in plan
        for reason in ('','interrupted','failed','timeout','pending','running','completed','checkmate'):
            expected=[]
            for g in st.rows('SELECT * FROM games WHERE tid=? ORDER BY number',(tid,)):
                a=st.one('SELECT reason FROM attempts WHERE id=?',(g['official'],))
                bad=st.one("SELECT 1 FROM attempts WHERE gid=? AND reason='interrupted'",(g['id'],))
                if (not reason or reason==g['state'] or reason==a['reason']
                    or reason=='failed' and (bad or a['reason'] in FAILURES)
                    or reason=='interrupted' and bad):
                    expected.append(g['number'])
            for offset in (0,1,8,15,18,22,30,52,59,60,87):
                view=game_page(st.db,tid,reason,offset,9)
                assert view['total']==len(expected)
                assert [g['number'] for g in view['items']]==expected[offset:offset+9]


def test_late_protocol_evidence_updates_work_queue_without_rescanning_history(tmp_path):
    with closing(Store(tmp_path)) as st:
        tid=tournament(st)['id']
        st.set_state(tid,'running');st.fill_queue(tid,2)
        g=st.claim(tid);aid=g['aid']
        st.log(aid,['Started'])
        assert not inventory(st)['legacy_logs']
        st.finish(aid,'1-0','timeout')
        assert not inventory(st)['legacy_logs']
        st.log(aid,['Late'])
        assert inventory(st)['legacy_logs']
        from arena.log_storage import pack_completed
        pack_completed(st.db,transaction=st.tx)
        assert not inventory(st)['legacy_logs']

