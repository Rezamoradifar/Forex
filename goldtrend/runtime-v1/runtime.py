from pathlib import Path
from contextlib import contextmanager
import os,subprocess,secrets,time,signal
BASE=Path(__file__).resolve().parent
ROOT=BASE/'root'
WINE=ROOT/'opt/wine-stable/bin/wine'
WINESERVER=ROOT/'opt/wine-stable/bin/wineserver'
PREFIX=BASE/'prefix'
@contextmanager
def session(label):
    env=os.environ.copy()
    env.update({'LD_LIBRARY_PATH':str(ROOT/'usr/lib/x86_64-linux-gnu')+':'+str(ROOT/'lib/x86_64-linux-gnu')+':'+str(ROOT/'opt/wine-stable/lib/wine/x86_64-unix'),'WINEPREFIX':str(PREFIX),'WINEARCH':'wow64','WINEDLLOVERRIDES':'mscoree,mshtml,winemenubuilder.exe=','WINEDEBUG':'fixme-all'})
    for k,n in [('XDG_CONFIG_HOME','xdg-config'),('XDG_CACHE_HOME','xdg-cache'),('XDG_DATA_HOME','xdg-data')]:
        p=BASE/n;p.mkdir(exist_ok=True);env[k]=str(p)
    display=next(n for n in range(93,100) if not Path('/tmp/.X'+str(n)+'-lock').exists() and not Path('/tmp/.X11-unix/X'+str(n)).exists())
    auth=BASE/'xauthority';auth.touch(mode=0o600,exist_ok=True);auth.chmod(0o600)
    env['DISPLAY']=':'+str(display);env['XAUTHORITY']=str(auth)
    subprocess.run([str(ROOT/'usr/bin/xauth'),'-f',str(auth),'add',env['DISPLAY'],'.',secrets.token_hex(16)],env=env,check=True,capture_output=True)
    cmd=[str(ROOT/'usr/bin/proot'),'-b',str(ROOT/'usr/bin/xkbcomp')+':/usr/bin/xkbcomp',str(ROOT/'usr/bin/Xvfb'),env['DISPLAY'],'-screen','0','1280x900x24','-nolisten','tcp','-auth',str(auth),'-xkbdir',str(ROOT/'usr/share/X11/xkb'),'-fp','built-ins','-noreset']
    (BASE/'logs').mkdir(mode=0o700,exist_ok=True)
    with (BASE/('logs/xvfb-'+label+'.log')).open('wb') as out:
        x=subprocess.Popen(cmd,env=env,stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
        try:
            for i in range(50):
                if Path('/tmp/.X11-unix/X'+str(display)).exists():break
                if x.poll() is not None:raise RuntimeError('Xvfb exited')
                time.sleep(.1)
            else:raise RuntimeError('Xvfb socket did not appear')
            yield env
        finally:
            subprocess.run([str(WINESERVER),'-k'],env=env,capture_output=True,timeout=10)
            if x.poll() is None:
                os.killpg(x.pid,signal.SIGTERM)
                try:x.wait(timeout=5)
                except subprocess.TimeoutExpired:os.killpg(x.pid,signal.SIGKILL);x.wait()
