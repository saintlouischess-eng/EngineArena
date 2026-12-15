"""Side-by-side analysis must never move the user's reference or count retries twice."""
from contextlib import closing
import json
import math
import pytest

from arena.store import Store
from arena.rating_center_report import report
from arena.rating_compare import score_summary
from test_rating_center import profile


def field(s):
    profiles=[profile('Seat '+str(i),1) for i in range(4)]
    t=s.create_tournament('Shared opponents',profiles,{'format':'round_robin','cycles':3},backup=False)
    tid=t['id'];s.set_state(tid,'running');s.fill_queue(tid,100)
    games=[];counters={}
    while g:=s.claim(tid):
        a,b=sorted((g['white'],g['black']))
        cycle=counters.get((a,b),0);counters[a,b]=cycle+1
        if a==0 and b==1:
            score=[1,0,.5,.5,1,.5][cycle]
        elif a==0:
            score=[.5,.5,1,.5,.5,1][cycle]
        elif a==1:
            score=[0,.5,.5,.5,.5,.5][cycle]
        else:
            score=[.5,.5,.5,.5,0,1][cycle]
        white=score if g['white']==a else 1-score
        result={1:'1-0',0:'0-1',.5:'1/2-1/2'}[white]
        s.finish(g['aid'],result,'fixture')
        games.append((a,b,g))
    s.set_state(tid,'paused')
    ids={r['name'].split(' · ')[0]:r['id'] for r in report(s.path,dict(view='compare'))['choices']}
    return tid,ids['Seat 0'],ids['Seat 1'],games


def test_contrast_respects_covariance_and_reverses_both_estimates(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid,a,b,games=field(s)
        before=s.rows('SELECT * FROM rc_anchors')
        report_before=report(s.path)
        ab=report(s.path,dict(view='compare',first=a,second=b))
        ba=report(s.path,dict(view='compare',first=b,second=a))
        assert s.rows('SELECT * FROM rc_anchors')==before
        assert ab['record']==dict(wins=2,draws=3,losses=1,games=6,points=3.5,white_games=3,black_games=3,score_pct=100*3.5/6)
        assert ab['direct']['pairs']==3 and ab['direct']['samples']==3
        assert ab['direct']['score_pct']==pytest.approx(100*3.5/6)
        assert ab['common']['opponents']==2
        assert ab['common']['first']['games']==12
        assert ab['common']['first']['score_pct']==pytest.approx(100*4/6)
        assert ab['common']['second']['score_pct']==pytest.approx(100*2.5/6)
        scores={r['id']:r['rating'] for r in report_before['items']}
        assert ab['gap']['delta']==pytest.approx(scores[a]-scores[b])
        assert ab['gap']['fitted_samples']==18
        assert ab['field_only']['fitted_samples']==15
        for key in ('gap','field_only'):
            assert ab[key]['status']=='estimated'
            assert ab[key]['delta']==pytest.approx(-ba[key]['delta'])
            assert ab[key]['ci']==pytest.approx([-v for v in reversed(ba[key]['ci'])])
            assert ab[key]['los']+ba[key]['los']==pytest.approx(100)
            assert ab[key]['score_pct']+ba[key]['score_pct']==pytest.approx(100)
        # Holding out the result in the estimator must agree with actually
        # removing every direct contribution in this disposable fixture.
        with s.tx():
            s.db.execute('DELETE FROM rc_games WHERE white IN (?,?) AND black IN (?,?)',(a,b,a,b))
            s.db.execute('UPDATE rc_pools SET revision=revision+1')
        holdout=report(s.path,dict(view='compare',first=a,second=b))
        assert holdout['record']['games']==holdout['direct']['games']==0
        assert holdout['gap']['delta']==pytest.approx(ab['field_only']['delta'])
        assert holdout['gap']['ci']==pytest.approx(ab['field_only']['ci'])


def test_no_comparison_when_separated_or_no_independent_field(tmp_path):
    from test_rating_center import tournament,finish
    with closing(Store(tmp_path)) as s:
        tid=tournament(s,cycles=2)
        finish(s,tid,['1-0','1-0','1/2-1/2'])
        x,y=report(s.path,{'view':'compare'})['choices']
        q=dict(view='compare',first=x['id'],second=y['id'])
        v=report(s.path,q)
        assert v['gap']['delta']==0 and v['gap']['ci'] is None
        assert v['record']['games']==3 and v['direct']['games']==2
        assert v['field_only']['delta'] is None
        assert v['common']['opponents']==0 and v['common']['first']['score_pct'] is None
        assert v['direct']['ci_pct'] is None
        assert v['direct']['conservative_pct']==[0,100]
        assert report(s.path,q|{'opponent_range':'100'})['field_only'] is None
        for invalid in [dict(first=x['id'],second=x['id']),dict(category='all'),dict(first='absent'),dict(export='txt')]:
            with pytest.raises(ValueError):report(s.path,q|invalid)


def test_mixed_direct_samples_have_independent_unit_weights():
    v=score_summary([[0,0,1],[0,0,1,0,0]],95)
    assert v['score_pct']==75 and v['samples']==2
    assert 0<v['ci_pct'][0]<75 and v['ci_pct'][1]==100
    assert score_summary([[0,0,0],[0]*5],95)['score_pct'] is None
