"""Private service for the single-account Momentum demo EA."""
import fcntl, hashlib, json, os, re, signal, subprocess, sys, time
from pathlib import Path
os.umask(0o077)
sys.dont_write_bytecode=True
home=Path(__file__).resolve().parent
assert os.geteuid()!=0 and home.stat().st_uid==os.geteuid()
assert (home.stat().st_mode & 0o077)==0
os.environ.clear()
os.environ.update(PATH='/usr/bin:/bin',HOME=str(home),LANG='C.UTF-8',TZ='UTC')
lib=home.parent/'runtime-v1'
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
if sha(lib/'runtime.py')!='44afc3049285621f6006bcfe54060d4ca1ce9f6df51b4c552fd6315096e1f725':
    sys.exit('Runtime changed; review required.')
sys.path.insert(0,str(lib))
import runtime as rt
rt.BASE=home
rt.PREFIX=home/'prefix'
mt=rt.PREFIX/'drive_c/MT5-Research'
files=mt/'MQL5/Files'
heartbeat=files/'trend32-health.txt'
permit=files/'trend32-permit.txt'
halt=home/'HOLD'
stop=home/'STOP'
quitfile=files/'shutdown.flag'
state=home/'state.json'
lock=home/'service.lock'
cfg=mt/'gold-32.ini'
preset=mt/'MQL5/Presets/Gold32.set'
ea=mt/'MQL5/Experts/GoldTrend32.ex5'
enable=home/'ENABLED'
# Only locally reviewed files may be pinned. Empty pins cannot pass verification.
LOCAL_EX5_SHA256 = ""
LOCAL_CONFIG_SHA256 = ""
LOCAL_PRESET_SHA256 = ""
def verify():
    try:return _verified()
    except OSError:return False
def _verified():
    if any(file.is_symlink() for file in (cfg,ea,preset,heartbeat,permit,files/'GoldV3-PAPER.csv')):return False
    return (sha(cfg)==LOCAL_CONFIG_SHA256
        and sha(ea)==LOCAL_EX5_SHA256
        and sha(preset)==LOCAL_PRESET_SHA256
        and not (mt/'MQL5/Experts/GoldActive.ex5').exists() and not (files/'active-permit.txt').exists()
        and not (mt/'MQL5/Experts/ForexMomentumAuto.ex5').exists() and not (files/'permit.txt').exists()
        and not (mt/'MQL5/Experts/GoldMomentumAuto.ex5').exists() and not (files/'gold-permit.txt').exists()
        and not (mt/'MQL5/Experts/GoldDefensive.ex5').exists() and not (files/'defensive-permit.txt').exists()
        and (files/'GoldV3-PAPER.csv').is_file() and not (mt/'bootstrap.ini').exists() and (files/'baseline.lock').is_file())
def write(p,message):
    tmp=p.with_name('.'+p.name+'.tmp')
    tmp.write_text(message)
    tmp.replace(p)
def acquire(f):
    try:fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return False
    return True
def running():
    with lock.open('a') as f:return not acquire(f)
def now():return int(time.time())
def recent():
    try:
        text=heartbeat.read_text('ascii').strip()
        if not re.fullmatch(r'[a-z0-9= -]{100,512}',text):return {}
        fields=dict((k,int(v)) for k,v in (part.split('=') for part in text.split()))
        if abs(now()-fields['utc'])<=20 and abs(now()-heartbeat.stat().st_mtime)<=20:return fields
    except (OSError,ValueError,KeyError):pass
    return {}
def wanted():
    return enable.is_file() and not (stop.exists() or halt.exists() or (files/'STOP').exists())
def classification(data):
    if not data:return 'STARTING'
    if data.get('active32')!=1 or data.get('gold')!=1 or (data['initialized'] and data.get('contract')!=1):return 'SAFETY_HOLD'
    if data['fault'] or (data['connected'] and not data['match'] and data['initialized']):return 'SAFETY_HOLD'
    if not data['connected']:return 'OFFLINE'
    if data['initialized'] and not data['demo']:return 'SAFETY_HOLD'
    if not (data['match'] and data['demo'] and data['initialized'] and data['risk']):return 'WAITING_FOR_DATA'
    if data.get('cap')!=3 or data.get('simok')!=1 or data.get('simopen') not in (0,1):return 'SAFETY_HOLD'
    demo=data.get('attempts',-1)
    virtual=data.get('simtoday',-1)
    if min(demo,virtual)<0 or demo+virtual!=data.get('used') or demo+virtual>3:return 'SAFETY_HOLD'
    if data['peak']:return 'PEAK_LIMIT'
    if data['daily']:return 'DAILY_LIMIT'
    if data.get('riskbp') not in (1,3,8):return 'RISK_HOLD'
    if data.get('h1')!=1:return 'WAITING_FOR_HISTORY'
    if not data['account']:return 'ACCOUNT_BLOCK'
    if not data['expert']:return 'BROKER_EA_DISABLED'
    if not (data['terminal'] and data['mql'] and data['input']):return 'TERMINAL_BLOCK'
    if not data.get('market'):return 'SYMBOL_BLOCK'
    if not data['sync'] or data['bars']<221:return 'WAITING_FOR_HISTORY'
    if data['positions'] or data['pending']:return 'POSITION_OR_ORDER'
    if data['simopen']:return 'PAPER_POSITION'
    if data['used']>=3:return 'DAILY_ATTEMPT_USED'
    if data.get('fresh')!=1 or not (0<=now()-data['utc']<=10):return 'WAITING_FOR_TICK'
    if not (0<=data.get('spread',-1)<=50):return 'SPREAD_FILTER'
    return 'READY'
def advance(history,d,label,stamp):
    # Require two increasing heartbeats. Duplicate reports can never extend a lease.
    if label!='READY':return (0,label,0)
    ts=d['utc']
    if not 0<=stamp-ts<=10 or ts<history:return (0,'WAITING_FOR_TICK',0)
    if not history:return (ts,'CONFIRMING',0)
    if ts==history:return (history,'ARMED' if d['armed'] else 'CONFIRMING',None)
    return (ts,'ARMED' if d['armed'] else 'ARMING',ts+15)
def record(label,data=None):
    info=dict(ts=now(),pid=os.getpid(),stage=label,ea=data or {})
    write(state,json.dumps(info,sort_keys=True)+'\n')
def report():
    data=recent()
    service=running()
    try:meta=json.loads(state.read_text())
    except (OSError,ValueError):meta={}
    print(json.dumps(dict(version='3.20',symbol="XAUUSD",period="M15",running=service,enabled=wanted(),held=halt.exists(),
        paused=stop.exists() or (files/'STOP').exists(),verified=verify(),heartbeat=data,
        state=meta.get('stage','NEW'),age_s=now()-meta.get('ts',now()),lease=permit.is_file())))
def shutdown(*unused):
    global ending
    ending=True
def idle_prefix():
    e=dict(os.environ,WINEPREFIX=str(rt.PREFIX),WINEARCH='wow64',
           LD_LIBRARY_PATH=':'.join(str(rt.ROOT/p) for p in
                ('usr/lib/x86_64-linux-gnu','lib/x86_64-linux-gnu','opt/wine-stable/lib/wine/x86_64-unix')))
    try:
        subprocess.run([str(rt.WINESERVER),'-w'],env=e,capture_output=True,timeout=5,check=True)
    except (subprocess.TimeoutExpired,subprocess.CalledProcessError):
        return False
    return True
def run_session():
    if not wanted() or ending:return
    if not idle_prefix():
        halt.touch()
        record('PREFIX_BUSY')
        return
    if not wanted() or ending:return
    heartbeat.unlink(missing_ok=True)
    permit.unlink(missing_ok=True)
    quitfile.unlink(missing_ok=True)
    record('STARTING')
    with rt.session('momentum') as env:
        if not wanted() or ending or not verify():return
        child=subprocess.Popen([str(rt.WINE),str(mt/'terminal64.exe'),'/portable',
            '/config:C:\\MT5-Research\\gold-32.ini'],cwd=mt,env=env,stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True)
        try:
            last_seen=last_good=now()
            history=0
            next_verify=0
            while wanted() and not ending:
                if now()>=next_verify:
                    if not verify():
                        halt.touch()
                        record('INTEGRITY_HOLD')
                        break
                    next_verify=now()+30
                child.poll() # Terminal may hand off to a signed platform update.
                d=recent()
                label=classification(d)
                if d:
                    last_seen=now()
                    if d['connected'] and d['match']:last_good=now()
                if label=='SAFETY_HOLD':
                    halt.touch()
                    record(label,d)
                    break
                history,label,expiry=advance(history,d,label,now())
                if not wanted() or ending or expiry==0:
                    permit.unlink(missing_ok=True)
                elif expiry is not None:
                    write(permit,str(expiry)+'\n')
                elif not permit.is_file():
                    label='CONFIRMING'
                record(label,d)
                if now()-last_seen>145 or now()-last_good>900:break
                time.sleep(3)
        finally:
            permit.unlink(missing_ok=True)
            quitfile.touch()
            try:subprocess.run([str(rt.WINESERVER),'-w'],env=env,capture_output=True,timeout=18)
            except subprocess.TimeoutExpired:pass
            child.poll()
def supervise():
    global ending
    ending=False
    token=lock.open('a')
    if not acquire(token) or not wanted():return
    signal.signal(signal.SIGTERM,shutdown)
    signal.signal(signal.SIGINT,shutdown)
    tries=[]
    try:
        while wanted() and not ending:
            if not verify():
                halt.touch()
                record('INTEGRITY_HOLD')
                break
            tries=[x for x in tries if now()-x<3600]
            if len(tries)>=4:
                halt.touch()
                record('RESTART_LIMIT')
                break
            tries.append(now())
            try:run_session()
            except Exception as e:
                record('ERROR_'+type(e).__name__)
            finally: permit.unlink(missing_ok=True)
            if wanted() and not ending:
                record('RETRY')
                for _ in range(25):
                    if not wanted() or ending:break
                    time.sleep(1)
    finally:
        permit.unlink(missing_ok=True)
        if not halt.exists():record('STOPPED')
def ensure():
    if wanted() and verify() and not running():
        # A previous supervisor may have exited without taking MT5 down.
        # Do not start a parallel terminal in a live prefix.
        if not idle_prefix():
            print('PREFIX_BUSY')
            return
        subprocess.Popen([sys.executable,'-I',str(home/'supervisor.py'),'run'],cwd=home,
            start_new_session=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,close_fds=True)
        time.sleep(1)
    report()
if __name__=='__main__':
    cmd=sys.argv[1] if len(sys.argv)>1 else 'status'
    if cmd=='run':supervise()
    elif cmd=='ensure':ensure()
    elif cmd=='status':report()
    elif cmd=='stop':
        stop.touch()
        (files/'STOP').touch()
        permit.unlink(missing_ok=True)
        report()
    else:sys.exit(2)
