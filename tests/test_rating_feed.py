"""A cached live update must be indistinguishable from a full SQL recompute."""
from contextlib import closing
import random

import pytest

from arena import rating_feed as feed,rating_center_report as rc
from arena.store import Store
from test_rating_center import tournament,finish,profile
from test_rating_pair_conditions import changed_pair


@pytest.fixture(autouse=True)
def low_threshold(monkeypatch):
    feed.clear()
    rc._cache.clear()
    monkeypatch.setattr(feed,'MIN_ROWS',1)
    yield
    feed.clear()
    rc._cache.clear()


def compare(s,tag='blitz'):
    q={'category':tag}
    stamp=feed.checkpoint(s.db,q,tag)
    actual=feed.read(s.db,s.path,s.workspace_identity,q,tag,stamp)
    expected=rc.data(s.db,q,tag)
    assert actual==expected
    return actual


def test_partial_legs_random_order_and_interleaved_single_games(tmp_path):
    with closing(Store(tmp_path)) as s:
        t=tournament(s,cycles=36)
        unpaired=tournament(s,paired=False,profiles=[profile('A'),profile('B')],cycles=24)
        rng=random.Random(1387)
        jobs=s.rows('SELECT id,tid FROM games ORDER BY tid,number')
        rng.shuffle(jobs)
        for i,g in enumerate(jobs):
            r=s.claim(g['tid'],g['id'])
            s.finish(r['aid'],['1/2-1/2','0-1','1-0'][rng.randrange(3)],'timeout' if i%17==0 else 'fixture')
            if i%7==0 or i+1==len(jobs):
                result=compare(s)
        assert result['pairs']==36 and result['unpaired']==24
        assert not result['sampling']['excluded_games']
        assert not feed.checkpoint(s.db,{'failures':'exclude'},'blitz')
        for opt,value in [('tid',t),('event','e'),('season',2),('conditions','config'),
                          ('hardware','abc'),('category','all'),('before',1000)]:
            assert feed.checkpoint(s.db,{opt:value},'blitz') is None


@pytest.mark.parametrize('gpu',[False,'gpu','legacy_gpu'])
def test_incompatible_conditions_and_device_rules_equal_sql(tmp_path,gpu):
    with closing(Store(tmp_path)) as s:
        tid,keys,_,_=changed_pair(s,gpu=gpu)
        old=compare(s)
        assert old['sampling']['compatible_update_pairs']==int(not gpu)
        game=s.one('SELECT id FROM games WHERE tid=? AND leg=0',(tid,))
        s.requeue(tid,[game['id']],mode='replacement')
        s.set_state(tid,'running')
        finish(s,tid,['1-0'])
        assert compare(s)['pairs']==0
        s.execute('UPDATE rc_games SET conditions=? WHERE tid=?',(keys[1],tid))
        assert compare(s)['pairs']==1


def test_insert_replace_rollback_wrong_identity_and_source_gates(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=tournament(s,cycles=4)
        finish(s,tid,['1-0','1/2-1/2','0-1'])
        original=compare(s)
        stamp=feed.checkpoint(s.db,{},'blitz')
        with pytest.raises(RuntimeError,match='simulated rollback'),s.tx():
            s.db.execute("UPDATE rc_games SET leg=0 WHERE tid=?",(tid,))
            assert feed.checkpoint(s.db,{},'blitz')[0]!=stamp[0]
            assert compare(s)['sampling']['identity_mismatch_games']==2
            raise RuntimeError('simulated rollback')
        assert compare(s)==original
        s.execute("INSERT OR REPLACE INTO rc_games SELECT * FROM rc_games WHERE tid=? LIMIT 1",(tid,))
        assert feed.checkpoint(s.db,{},'blitz')[0]!=stamp[0]
        assert compare(s)==original
        s.execute('UPDATE rc_sources SET enabled=0 WHERE tid=?',(tid,))
        assert not compare(s)['observations']
        s.execute('UPDATE rc_sources SET enabled=1 WHERE tid=?',(tid,))
        assert compare(s)==original
        s.execute("DELETE FROM rc_games WHERE leg=1")
        assert compare(s)['sampling']['incomplete_pair_games']==2


def test_invalid_extra_leg_and_large_append_rebuild(tmp_path,monkeypatch):
    with closing(Store(tmp_path)) as s:
        tid=tournament(s,cycles=5)
        finish(s,tid,['1-0','0-1'])
        compare(s)
        with s.tx():
            row=dict(s.db.execute("SELECT * FROM rc_games LIMIT 1").fetchone())
            row.update(gid='extra',aid='other')
            s.db.execute('INSERT INTO rc_games VALUES('+','.join('?' for k in row)+')',list(row.values()))
        assert compare(s)['sampling']['incomplete_pair_games']==3
        monkeypatch.setattr(feed,'MAX_APPEND',1)
        finish(s,tid,['0-1','1-0','1/2-1/2'])
        compare(s)
        # Changing the anchor must update the fresh fit even if no game arrived.
        ref=s.one('SELECT white FROM rc_games LIMIT 1')['white']
        s.execute("INSERT OR REPLACE INTO rc_anchors VALUES('main','blitz',?,?)",(ref,3600))
        assert compare(s)['anchor']['rating']==3600


def test_capped_feed_falls_back_to_sql(tmp_path,monkeypatch):
    with closing(Store(tmp_path)) as s:
        tid=tournament(s,cycles=3)
        finish(s,tid,['1-0','0-1'])
        monkeypatch.setattr(feed,'MAX_LINKS',0)
        stamp=feed.checkpoint(s.db,{},'blitz')
        assert feed.read(s.db,s.path,s.workspace_identity,{},'blitz',stamp) is None
        assert rc.report(s.path)['counted_games']==2
