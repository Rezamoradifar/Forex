#!/usr/bin/env python3
"""OFX enrollment installer. Source files are assembled into one downloadable installer."""
import ast, base64, fcntl, getpass, hashlib, importlib.util, json, os, re, secrets, shutil, signal, stat, subprocess, sys, tempfile, time, zlib
from pathlib import Path
from http.client import HTTPConnection

PAYLOAD=None
APP=Path('/opt/ofx-onigama/ofx.py')
READY=Path('/run/ofx-onigama/ready')
HOME=Path('/opt/ofx-brief')
CONF=Path('/etc/ofx-brief')
SYSTEM=Path('/etc/systemd/system')
MAIL=SYSTEM/'ofx-brief.service'
DROP=SYSTEM/'ofx-onigama.service.d/90-ofx-brief.conf'
BOT='ofx-onigama.service'
BASE='586b5f2bc6eaaf1ef6e0b2bc350a2bd708712cc0076eb224d2192efabafd6076'
SUPPORTED=(BASE,'c8edc782cb2c510a040f3bb0107e3ab5adb274c83adc65599d5f3e899f417fca','c984c6ec7a0f05ca33c74866b3998c01b5656c5d35506eec1b67353f1a7e7817','f41cd6d64aab27f679cbe973285e1874c044bf9f9742f9e2286b69cab86d90f8')
URL='https://t.me/Onigama_bot?start=sitebrief'
def sha(data):return hashlib.sha256(data).hexdigest()
def require(cond,why):
    if not cond: raise RuntimeError(why)
def ctl(*args,strict=True):
    return subprocess.run(['systemctl',*args],check=strict,timeout=140).returncode==0
def active(unit):return ctl('is-active','--quiet',unit,strict=False)
def put(path,data,mode):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o755)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
        os.fchmod(f.fileno(),mode)
    os.replace(f.name,path)
def module(name,src):
    spec=importlib.util.spec_from_file_location(name,src)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
def ping(key):
    con=HTTPConnection('127.0.0.1',18764,timeout=3)
    try:
        con.request('POST','/internal/stats','{}',{'Content-Type':'application/json','X-OFX-Key':key})
        r=con.getresponse()
        status=json.loads(r.read())
        return r.status==200 and status.get('mail_ready') is True and status.get('campaign_ready') is True
    except Exception:return False
    finally:con.close()
def configure(svc,existing):
    if existing and '--configure' not in sys.argv:
        if '--web' in sys.argv:
            domain=input('Existing HTTPS hostname, without path: ').strip().lower()
            require(re.fullmatch('[a-z0-9.-]{3,200}',domain) and '.' in domain,'Invalid hostname')
            subprocess.run(['/usr/bin/python3','-I','-c','import waitress'],check=True)
            existing['url']='https://'+domain+'/ofx/'
        return existing
    require(sys.stdin.isatty(),'Run with a terminal. Do not pipe this script to Python.')
    print('Use your dedicated SMTP credentials. Never enter your normal mailbox password.')
    host=input('SMTP server name: ').strip().lower()
    require(re.fullmatch(r'[a-z0-9.-]{3,200}',host) and '.' in host,'Invalid SMTP hostname')
    port=int(input('TLS port [587 or 465, default 587]: ').strip() or '587')
    require(port in (465,587),'Use port 465 or 587')
    sender=svc.normalize(input('Verified From email: '))
    user=input('SMTP username [default: From email]: ').strip() or sender
    pwd=getpass.getpass('SMTP sending key or app password (hidden): ')
    if host=='smtp.gmail.com':pwd=pwd.replace(' ','')
    require(pwd and '\r' not in user and '\n' not in user,'No credentials supplied.')
    url=existing.get('url','')
    if '--web' in sys.argv:
        domain=input('Existing HTTPS hostname, without path: ').strip().lower()
        require(re.fullmatch('[a-z0-9.-]{3,200}',domain) and '.' in domain,'Invalid hostname')
        url='https://'+domain+'/ofx/'
    if url:
        subprocess.run(['/usr/bin/python3','-I','-c','import waitress'],check=True)
    return dict(host=host,port=port,user=user,sender=sender,password=pwd,url=url,key=existing.get('key') or secrets.token_hex(32))

def setup_campaign(svc,cfg,existing,publisher):
    old=existing.get('campaign',{})
    if old and '--campaign' not in sys.argv and '--web' not in sys.argv:
        cfg['campaign']=old
    else:
        require(sys.stdin.isatty(),'Run the installer from an interactive terminal.')
        # Read the saved constant as data. Never execute publisher code in the installer.
        links=[n.value.value for n in ast.parse(publisher).body if isinstance(n,ast.Assign)
               and any(isinstance(v,ast.Name) and v.id=='REGISTER' for v in n.targets)
               and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str)]
        saved=old.get('referral') or (links[0] if len(links)==1 else '')
        print('Current Oro referral link:',saved or '(missing)')
        print('This link previously returned HTTP 403. Open it in your browser and check the referral first.')
        link=input('Official Oro referral URL [Enter keeps the current link]: ').strip() or saved
        address=input('Public business postal address for the email footer'+(' [Enter keeps current]' if old else '')+': ').strip() or old.get('address','')
        require(8<=len(address)<=190 and address.isprintable(),'Enter a real, single-line business mailing address (8-190 characters).')
        print('8 weekly partner emails per confirmed subscriber. Telegram controls: /campaignpreview /campaignpause /campaignresume')
        print('For HTTPS web mode, verify the existing /ofx/ proxy and removal links first.' if cfg.get('url') else 'Removal links open the Onigama Telegram bot.')
        agree=input('Link verified in your browser and ready to enable at the next 11:00 Tehran window? [y/N] ').strip().lower()
        cfg['campaign']=dict(referral=link,address=address,revision=secrets.token_hex(12),enabled=agree in ('y','yes'))
    try:svc.check_config(cfg)
    except ValueError as exc:raise RuntimeError('Campaign setup failed. '+str(exc)+'. No changes.') from None

def patch(base):
    require(sha(base.encode())==BASE,'Unexpected publisher after conversion')
    a='def process(db,msg,now):'
    b='def upload_chart(chat,caption,photo,markup):'
    require(base.count(a)==base.count(b)==1,'Unknown hooks')
    base=base.replace(a,"""import importlib.util as _brief_lib
_brief_spec=_brief_lib.spec_from_file_location('ofx_brief_bot','/opt/ofx-brief/ofx_bot.py')
_brief_bot=_brief_lib.module_from_spec(_brief_spec)
_brief_spec.loader.exec_module(_brief_bot)
def process(db,msg,now):
    if _brief_bot.handle(msg,now,OWNER,api):return""")
    base=base.replace(b,b+"""
    if chat==CHANNEL:
        markup={'inline_keyboard':list(markup.get('inline_keyboard',[]))+[[{'text':'Get the email brief','url':'https://t.me/Onigama_bot?start=brief'}]]}""")
    base=base.replace('/hub — Market tools','/brief — Newsletter signup\\n/leads — Private subscription totals\\n/hub — Market tools')
    base=base.replace("if cmd=='/start' and (payload=='sponsor'","if cmd=='/start' and not payload and uid!=OWNER:return hub(db,uid,'/hub','',now)\n    if cmd=='/start' and (payload=='sponsor'")
    base=base.replace("Onigama FX\\n/markets - prices","Onigama FX\\n/brief - Email newsletter\\n/markets - prices")
    hook="    ready=Path(os.environ['RUNTIME_DIRECTORY'])/'ready'"
    require(base.count(hook)==1,'Unknown readiness check')
    base=base.replace(hook,hook+"""
    try:
        if _brief_bot._post('stats',{})[0]==200:
            ready.with_name('brief-ready').write_text('OK')
    except Exception:
        print('Enrollment service not ready yet',flush=True)""")
    compile(base,'ofx.py','exec')
    return base.encode()
def stage(work,current):
    if sha(current)==BASE:base=current.decode()
    else:
        temp=work/'oro.py'
        subprocess.run([sys.executable,'-I','-B',str(work/'migrate.py'),str(APP),str(temp)],check=True,timeout=90)
        base=temp.read_text()
    return patch(base)
def check_live(key):
    for _ in range(20):
        if active(MAIL.name) and ping(key):return
        time.sleep(1)
    raise RuntimeError('Local enrollment service did not start.')
def check_bot():
    for _ in range(120):
        if active(BOT) and READY.is_file() and READY.read_text().strip() in ('PHOTO_ON','PHOTO_OFF'):
            require(READY.with_name('brief-ready').is_file(),'Publisher could not contact local enrollment service.')
            return
        time.sleep(1)
    raise RuntimeError('Bot readiness timed out')
def restore(back,files,enabled,running):
    ctl('stop',BOT,strict=False)
    ctl('stop',MAIL.name,strict=False)
    if not enabled:ctl('disable',MAIL.name,strict=False)
    for i,p in enumerate(files):
        f=back/str(i)
        if f.exists():put(p,f.read_bytes(),stat.S_IMODE(f.stat().st_mode))
        elif p.exists():p.unlink()
    ctl('daemon-reload')
    if enabled:ctl('enable',MAIL.name)
    if running:ctl('start',MAIL.name)
    ctl('start',BOT)
def run(work):
    require(APP.is_file() and not APP.is_symlink() and (Path('/etc/ofx-onigama')/'installed-by-ofx').is_file(),'Existing OFX publisher required.')
    require(active(BOT),'Start your existing OFX service first.')
    require(not APP.parent.is_symlink() and not HOME.is_symlink() and not CONF.is_symlink(),'Unexpected linked directory')
    current=APP.read_bytes()
    marker=CONF/'publisher.sha256'
    prior=marker.is_file()
    if prior:
        require(marker.read_text().strip()==sha(current),'Publisher changed after installation. No changes.')
        require((CONF/'mail.json').is_file(),'Existing configuration missing')
    else:
        require(sha(current) in SUPPORTED,'Requires the original Radar 3, Seven, Hub or Oro build.')
        require(not any(p.exists() for p in (MAIL,DROP,HOME,CONF)),'Existing unrelated files at target. No changes.')
    version=CONF/'brief.sha256'
    current_build=sha(Path(__file__).read_bytes())
    if '--check' in sys.argv or (prior and version.is_file() and version.read_text().strip()==current_build and not sys.argv[1:]):
        require(prior,'Not installed')
        require((HOME/'campaign.py').exists(),'Older Brief installed. Run this installer without --check to upgrade.')
        require(active(MAIL.name) and ping((CONF/'key').read_text().strip()),'Local mail service unavailable.')
        print('OFX Brief installed. Check /leads and /campaign. Website button:',URL)
        return
    require(PAYLOAD,'Use the bundled release installer')
    bundle=json.loads(zlib.decompress(base64.b64decode(PAYLOAD)))
    for k in ('server.py','ofx_bot.py','campaign.py','promo.py','landing.html','ofx-brief.service','website.nginx','button.html','migrate.py'):
        (work/k).write_text(bundle[k],encoding='utf-8')
    publisher=current if prior else stage(work,current)
    svc=module('enrollment',work/'server.py')
    module('bot_news',work/'ofx_bot.py')
    if not prior:
        import socket
        with socket.socket() as sock:sock.bind(('127.0.0.1',18764))
    existing=json.loads((CONF/'mail.json').read_text()) if prior else {}
    cfg=configure(svc,existing.copy())
    setup_campaign(svc,cfg,existing,publisher)
    try:svc.smtp(cfg).close()
    except Exception as e:
        raise RuntimeError('SMTP TLS/login failed ('+type(e).__name__+'). Check host, port and sending credential. No changes.') from None
    print('SMTP authentication OK. No marketing mail sent.')
    drop='[Service]\nLoadCredential=ofxkey:/etc/ofx-brief/key\nEnvironment="OFX_LEADS_URL='+cfg['url']+'"\n'
    files={HOME/k:((work/k).read_bytes(),0o644) for k in ('server.py','ofx_bot.py','campaign.py','promo.py','landing.html','website.nginx','button.html')}
    files.update({version:(current_build.encode(),0o600),CONF/'mail.json':(json.dumps(cfg).encode(),0o600),CONF/'key':(cfg['key'].encode(),0o600),marker:(sha(publisher).encode(),0o600),MAIL:((work/'ofx-brief.service').read_bytes(),0o644),DROP:(drop.encode(),0o644),APP:(publisher,0o644)})
    for p in files:
        require(not p.is_symlink() and not p.parent.is_symlink(),'Unexpected symbolic link')
    back=Path(tempfile.mkdtemp(prefix='ofx-brief-rollback-',dir='/root'))
    for i,p in enumerate(files):
        if p.exists():shutil.copy2(p,back/str(i))
    (back/'paths.json').write_text(json.dumps(list(map(str,files))))
    print('Private backup:',back)
    enabled=prior and ctl('is-enabled','--quiet',MAIL.name,strict=False)
    running=prior and active(MAIL.name)
    try:
        for folder,mode in ((HOME,0o755),(CONF,0o700),(DROP.parent,0o755)):
            if not folder.exists():
                folder.mkdir()
                folder.chmod(mode)
        for p,(data,mode) in files.items():
            if p not in (APP,DROP):put(p,data,mode)
        ctl('daemon-reload')
        ctl('enable',MAIL.name)
        ctl('restart',MAIL.name)
        check_live(cfg['key'])
        ctl('stop',BOT)
        READY.unlink(missing_ok=True)
        READY.with_name('brief-ready').unlink(missing_ok=True)
        for p in (APP,DROP):put(p,*files[p])
        ctl('daemon-reload')
        ctl('start',BOT)
        check_bot()
        check_live(cfg['key'])
    except BaseException:
        print('Installation interrupted. Restoring previous publisher.')
        restore(back,files,enabled,running)
        if not prior:
            for d in (HOME,CONF,DROP.parent):
                try:d.rmdir()
                except OSError:pass
        raise
    print('OFX BRIEF READY |',READY.read_text().strip(),'| /leads | /brief')
    print('OFX CAMPAIGN READY | /campaign | /campaignpreview | /campaignpause | /campaignresume')
    if not existing.get('campaign') or '--campaign' in sys.argv or '--web' in sys.argv:
        print('Scheduled for the next window.' if cfg['campaign']['enabled'] else 'Paused. Once verified, send /campaignresume privately to the bot.')
    print('Website:',URL)
    if cfg['url']:print('Optional web path requires your existing Nginx server to include /opt/ofx-brief/website.nginx:',cfg['url'])
if __name__=='__main__':
    os.umask(0o077)
    os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
    try:
        require(os.getuid()==0,'Run as root')
        require(set(sys.argv[1:])<={'--configure','--check','--web','--campaign'},'Unknown option')
        signal.signal(signal.SIGTERM,lambda *_:sys.exit(1))
        with open('/run/ofx-onigama-install.lock','a') as lock,tempfile.TemporaryDirectory(prefix='ofx-install-',dir='/run') as work:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            run(Path(work))
    except RuntimeError as err:sys.exit(str(err))
    except Exception as err:sys.exit('Installer stopped: '+type(err).__name__+'. Check service state. Never share credentials.')
