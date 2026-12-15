"""Packed technical summary and full evidence have equivalent statistics."""
from contextlib import closing
from unittest.mock import patch

import chess
import pytest

from arena.engine_readout import collect
from arena.game_archive import find,Record
from arena.store import Store
from arena.report_evidence import collect as evidence
from arena.compact_copy import convert
from test_engine_readout import displayed


def trace(s,black_first=False,mode='archive',nodes_only=False):
    position=chess.Board()
    if black_first:position.push_uci('e2e4')
    cfg={'recording_mode':mode,'cycles':3}
    if nodes_only:cfg['time_control']={'kind':'nodes','nodes':1000}
    tid=s.create_tournament('Metrics',[{'name':'A'},{'name':'B'}],cfg,
              [{'fen':position.fen(),'name':'Test'}],backup=False)['id']
    s.set_state(tid,'running');s.fill_queue(tid,6)
    for j in range(6):
        g=s.claim(tid);board=position.copy(stack=False)
        sequence=['g1f3','g8f6','f3g1','f6g8']
        if black_first:sequence=['g8f6','g1f3','f6g8','f3g1']
        moves=[]
        for i,uci in enumerate(sequence*20):
            m=board.parse_uci(uci);san=board.san(m);board.push(m)
            info={'depth':(i+1 if i>3 else -1),'cp':3,'nodes':350+i,'tbhits':i,'time':5+i,
                  'seldepth':i+2,'nps':9000+10*i,'hashfull':min(1000,i*15),'wdl':[250,400,350]}
            if i==7:info={'source':'book'}
            if i==10:info.pop('cp');info['mate']=4
            if i==2:info['wdl']=[1,4,9]
            clock={'white':{'remaining':2.09-i*.036},'black':{'remaining':1.32-i*.027}}
            moves.append((g['aid'],i+1,uci,san,board.fen(),.0195+i*.0035,clock,info,['# note '+str(i)]))
        s.move_batch(moves);s.finish(g['aid'],'1/2-1/2','threefold_repetition')
    s.set_state(tid,'paused')
    s.export_pending()
    return tid,g


def close_enough(a,b):
    assert type(a)==type(b)
    if isinstance(a,list):
        assert len(a)==len(b)
        for x,y in zip(a,b):close_enough(x,y)
    elif isinstance(a,dict):
        assert set(a)==set(b)
        for k in a:close_enough(a[k],b[k])
    elif isinstance(a,float):
        assert a==pytest.approx(b,rel=1e-12,abs=1e-12)
    else:assert a==b


@pytest.mark.parametrize('black_first',[True,False])
@pytest.mark.parametrize('nodes_only',[True,False])
def test_summary_pass_matches_legal_replay(tmp_path,black_first,nodes_only):
    with closing(Store(tmp_path)) as s:
        tid,g=trace(s,black_first,nodes_only=nodes_only)
        saved=find(s.db,g['aid'])
        assert saved.measurements(not black_first)
        assert saved.measurements(black_first) is None
        assert len(list(saved.logs()))==80
        assert len(list(saved.logs(True)))==80
        params=(s,tid,s.runtime_tournament(tid)['settings'],displayed(s,tid),[])
        with patch.object(Record,'moves',side_effect=AssertionError('Unneeded raw move scan')):
            fast=collect(*params)
        with patch.object(Record,'measurements',return_value=None):slow=collect(*params)
        close_enough(fast,slow)
        assert sum(group['moves'] for row in fast.values() for group in row)==6*79
        assert all(('remaining' in row[0]['metrics'])!=nodes_only for row in fast.values())


def test_copy_from_classic_creates_verified_measurements(tmp_path):
    with closing(Store(tmp_path/'base')) as s:
        tid,g=trace(s,True,'classic')
        original=collect(s,tid,s.runtime_tournament(tid)['settings'],displayed(s,tid),[])
    convert(tmp_path/'base',tmp_path/'copy',workers=2)
    with closing(Store(tmp_path/'copy')) as s:
        assert find(s.db,g['aid']).measurements(False)
        fast=collect(s,tid,s.runtime_tournament(tid)['settings'],displayed(s,tid),[])
        close_enough(original,fast)


def test_shared_process_launch_is_never_counted_as_overlapping_itself(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=s.create_tournament('Process lifetime',[{'name':'A'},{'name':'B'}],
               {'cycles':4,'reuse_engines':True},backup=False)['id']
        s.set_state(tid,'running');s.fill_queue(tid,8)
        for k in range(8):
            game=s.claim(tid)
            aid=game['aid']
            for side in ('white','black'):
                s.record_engine_evidence(aid,side,{'process_reused':bool(k)},1.0,None)
            s.finish(aid,'1/2-1/2','fixture')
            s.execute('UPDATE attempts SET started=?,ended=? WHERE id=?',(2.+k*3,3.+k*3,aid))
        s.set_state(tid,'paused')
        stats=evidence(s,tid,s.runtime_tournament(tid)['settings'],displayed(s,tid))
        assert stats['process_peaks']=={'ungrouped engine processes':2}
        assert stats['peaks']['Games']==1
        from arena.tournament_report import render
        report=render(s.path,tid,technical=True)
        assert report.count('<td>Engine process</td><td>New process</td>')==2
        assert report.count('<td>Engine process</td><td>Reused process</td>')==2
        assert '<td>Engine process</td>' not in render(s.path,tid,technical=False)
