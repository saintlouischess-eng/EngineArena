"""Run UI checks against three launches of a fresh, isolated workspace."""
from pathlib import Path
import json, secrets, subprocess, sys, time, urllib.request, tempfile
from contextlib import closing
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from arena.store import Store

def main():
    test=ROOT/'test-output'
    test.mkdir(exist_ok=True)
    desktop_worker=[str(Path(sys.argv[1]).resolve())] if len(sys.argv)>1 else [sys.executable,str(ROOT/'worker.py')]
    with tempfile.TemporaryDirectory(prefix='layout-check-',dir=test) as folder:
        folder=Path(folder)
        ui={'deskTab':'games','workspaceMode':'desk','searchStats':{'scale':120,'columns':3},
            'panels':{'live':{'cardColumns':3}},'fontSize':16,'layouts':{'Older':{'panels':{'live':{'cardColumns':2}},'split':59}}}
        with closing(Store(folder)) as s:
            s.create_tournament('Layout check',[dict(name=n,sha256=n,path='fixture.exe',threads=1) for n in ['Example A','Example B']],{},backup=False)
            s.save_display(json.dumps(ui))
        ready=folder/'ready.json'
        for phase,want in enumerate([False,True,False]):
            ready.unlink(missing_ok=True)
            nonce=secrets.token_hex(32)
            child=subprocess.Popen([*desktop_worker,'--token',nonce,'--data',str(folder),'--ready',str(ready)],cwd=ROOT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            info=None
            try:
                for _ in range(300):
                    if ready.exists():break
                    if child.poll() is not None:raise RuntimeError('Preview worker stopped early')
                    time.sleep(.1)
                info=json.loads(ready.read_bytes())
                assert info['token']==nonce and info['maximize'] is want
                subprocess.run(['node',str(ROOT/'scripts/validate_startup_layout.cjs'),str(ready),str(phase)],check=True,cwd=ROOT,timeout=80)
            finally:
                if info and child.poll() is None and info.get('token')==nonce:
                    req=urllib.request.Request(f"http://127.0.0.1:{info['port']}/api/shutdown",data=b'{}',headers={'X-Arena-Token':info['token'],'Content-Type':'application/json'})
                    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=10):pass
                try:child.wait(15)
                except subprocess.TimeoutExpired:child.kill();child.wait();raise
            assert child.returncode==0
        with closing(Store(folder)) as s:
            assert not s.db.execute('select count(*) from attempts').fetchone()[0]
            prefs=json.loads(s.db.execute("select body from preferences where name='ui'").fetchone()[0])
            assert prefs['startupLayout']=='' and 'Older' in prefs['layouts']
        print('Three clean restarts, layout selection, legacy loading and deletion passed.')

if __name__=='__main__':main()
