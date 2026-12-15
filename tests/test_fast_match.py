"""Fast-match operation remains optional and auditable."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import sys
from unittest.mock import patch

import chess
import pytest

from arena import game_archive
from arena.models import FAILURES
from arena.runner import Runner, Database
from arena.store import Store,SavingError
from arena.resources import usage,game_cost
from test_game_archive import create,begin


PEER=r'''
import sys,os
file,name,policy=sys.argv[1:]
game=0
with open(file+'.'+name+'.'+str(os.getpid()),'a',encoding='utf8') as out:
    for raw in sys.stdin:
        cmd=raw.strip()
        print(os.getpid(),name,cmd,file=out,flush=True)
        if cmd=='uci':
            print('id name '+name)
            if policy!='without':print('option name CLEAR HASH type button')
            print('uciok',flush=True)
        if cmd=='ucinewgame':
            game+=1
            if policy=='die' and game==2:break
        if cmd=='isready':print('readyok',flush=True)
        if cmd.startswith('go '):
            print('info depth 3 score cp 13 nodes 2 pv e2e4')
            print('bestmove e2e4',flush=True)
        if cmd=='quit':break
'''


async def match(path,policy='normal',enabled=True,n=8):
    file=path/'peer.py'
    file.write_text(PEER)
    output=path/'commands.txt'
    profiles=[{'id':name,'name':name,'path':sys.executable,'threads':1,'hash':8,
               'args':['-u',str(file),str(output),name,policy]} for name in ('A','B')]
    db=await Database().open(path)
    r=Runner(db)
    try:
        t=await db.call('create_tournament','Test',profiles,
           {'format':'match','cycles':n//2,'concurrency':1,'max_plies':1,'reuse_engines':enabled,
            'recording_mode':'archive','time_control':{'kind':'fischer','seconds':1,'increment':0}},
           backup=False)
        tid=t['id']
        await db.call('set_state',tid,'running')
        await r.start()
        async def wait():
            while True:
                assert not r.error,r.error
                if (await db.call('runtime_tournament',tid))['state']=='completed' and not r.pool.idle:
                    break
                await asyncio.sleep(.025)
        await asyncio.wait_for(wait(),55)
        summary=r.pool.status()
        assert r.completed==n
        assert summary['idle_processes']==0
        assert r.status()['engine_process_bound']==0
        assert r.db.metrics()['moves']['committed']==n
        assert r.db.metrics()['results']['committed']==n
        assert (await db.call('one','SELECT count(*) n FROM attempt_engines'))['n']==n*2
        assert (await db.call('one','SELECT count(*) n FROM rc_games'))['n']==n
        assert not await db.call('one',"SELECT 1 FROM attempts WHERE reason!='max_plies_adjudication' LIMIT 1")
        engine_states=await db.call('rows','SELECT body FROM engine_evidence')
        pgn=(path/'games.pgn').read_text()
        assert ('ProcessPolicy' in pgn)==enabled
        assert pgn.count('[White "A"]')==pgn.count('[White "B"]')==n//2
        assert ('Reused, Clear Hash' in pgn)==(enabled and policy=='normal')
        assert any(json.loads(e['body']).get('process_reused') for e in engine_states)==(enabled and policy=='normal')
    finally:
        await r.close()
    # Each child owns its file. Two Windows processes appending "quit" to
    # the same stream can overwrite one another at a simultaneous shutdown.
    lines=[line for file in sorted(path.glob('commands.txt.*')) for line in file.read_text().splitlines()]
    return lines,summary


def test_rating_display_distinguishes_process_policies():
    from arena.rating_compute import label
    fresh={'version':'A'}
    assert label(fresh,1)=='A · 1 thread'
    assert label(dict(fresh,process_policy='clear_hash_v1'),1)=='A · 1 thread · Match reuse'


def test_reset_and_swap_exact_profiles_between_colors(tmp_path):
    lines,metrics=asyncio.run(match(tmp_path))
    for name in ('A','B'):
        commands=[x.split(' ',2)[2] for x in lines if x.split(' ')[1]==name]
        assert commands.count('uci')==1
        assert commands.count('ucinewgame')==8
        assert commands.count('setoption name CLEAR HASH')==7
        assert commands.count('quit')==1
        for idx,c in enumerate(commands):
            if c=='setoption name CLEAR HASH':
                assert commands[idx+1:idx+3]==['ucinewgame','isready']
    assert metrics['fresh_processes']==2
    assert metrics['reused_processes']==14


@pytest.mark.parametrize(('policy','enabled'),[('normal',False),('without',True),('die',True)])
def test_unsupported_or_stale_engines_fall_back_no_spurious_loss(tmp_path,policy,enabled):
    lines,metrics=asyncio.run(match(tmp_path,policy,enabled,4))
    assert metrics['reused_processes']==0
    assert metrics['fresh_processes']==8
    assert metrics['reset_fallbacks']==(6 if policy=='die' else 0)
    assert sum(line.endswith(' uci') for line in lines)==8


def test_bounded_recycling(tmp_path):
    with patch('arena.engine_pool.MAX_GAMES',3):
        lines,metrics=asyncio.run(match(tmp_path,n=8))
    assert metrics['fresh_processes']==6
    assert metrics['reused_processes']==10
    assert sum(line.endswith(' quit') for line in lines)==6


def test_reservations_obey_resource_budget_and_schedule(tmp_path):
    with closing(Store(tmp_path)) as s:
        profiles=[{'name':'A','threads':3,'hash':16,'extra_memory_mb':0},
                  {'name':'B','threads':1,'hash':32,'extra_memory_mb':0}]
        t=s.create_tournament('Budget',profiles,{'cycles':12,'concurrency':28,'cpu_budget':8,
             'memory_budget_mb':256,'schedule_order':'balanced'},backup=False)
        tid=t['id']
        s.set_state(tid,'running');s.fill_queue(tid,24)
        admission=t['settings']
        used=usage([])
        batch,reason=s.dispatch_match(tid,used,admission,28)
        assert 'CPU' in reason and len(batch)==2
        assert used==usage([])
        assert [g['id'] for g,_,_ in batch]==[x['id'] for x in s.rows('SELECT id FROM games ORDER BY schedule_index,number LIMIT 2')]
        assert {g['white'] for g,_,_ in batch}=={0,1}
        for g,wp,bp in batch:
            clocks=json.loads(s.one("SELECT clocks FROM attempts WHERE id=?",(g['aid'],))['clocks'])
            assert clocks['white']['elapsed']==clocks['black']['elapsed']==0
            assert wp['name']==profiles[g['white']]['name']
        busy=usage([{'resource_cost':game_cost(*profiles)}]*2)
        assert not s.dispatch_match(tid,busy,admission,12)[0]
        s.set_state(tid,'draining')
        assert s.dispatch_match(tid,used,admission,10)==([],'')


def test_fast_policy_restrictions(tmp_path):
    with closing(Store(tmp_path)) as s:
        profiles=[{'name':'A'},{'name':'B'}]
        for options in ({'ponder':True},{'format':'round_robin'},{'reuse_engines':'yes'}):
            with pytest.raises(ValueError,match='reuse'):
                s.prepare_tournament(profiles,{'reuse_engines':True}|options)
        with pytest.raises(ValueError,match='reuse'):
            s.prepare_tournament([profiles[0]|{'gpu_group':'gpu'},profiles[1]],{'reuse_engines':True})
        assert not s.prepare_tournament(profiles,{})[1].get('reuse_engines')


def test_finish_group_is_atomic_on_media_failure(tmp_path):
    with closing(Store(tmp_path)) as s:
        tid=create(s)
        a,b=begin(s,tid),begin(s,tid)
        payload=[(g['aid'],'1-0','checkmate','',{},dict(white={},black={}),[['last dialogue']]) for g in (a,b)]
        sync=game_archive.sync_files
        with patch('arena.game_archive.sync_files',side_effect=OSError('Disk full')):
            with pytest.raises(SavingError):
                s.finish_batch(payload)
        for table in ('outbox','rc_games','game_records','game_archives'):
            assert not s.one('SELECT 1 FROM '+table)
        assert s.one('SELECT count(*) n FROM moves')['n']==14
        assert s.one('SELECT count(*) n FROM attempts WHERE ended IS NULL')['n']==2
        s.failure=''
        with patch('arena.game_archive.sync_files',wraps=sync) as flush:
            results=s.finish_batch(payload)
            assert flush.call_count==1 and len(flush.call_args[0][0])==1
        assert all(x['result']=='1-0' for x in results)
        assert s.snapshot(tid)['complete_pairs']==1
        assert (tmp_path/'games.pgn').read_text().count('[Event ')==2
