"""OFX enrollment service. Weekly opt-in emails with no list upload or public read API."""
import base64, csv, hashlib, hmac, html, io, json, os, re, secrets, smtplib, sqlite3, ssl, sys, threading, time
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

BASE=Path(__file__).resolve().parent
# The service and installer run with -I. Load only their adjacent, root-owned modules.
sys.path.insert(0,str(BASE))
from campaign import Campaign, check_config

VERSION='ofx-email-v1'
POLICY='Onigama FX market updates and occasional partner offers by email, up to three emails a week.'
def now():
    return int(time.time())
def stamp(t):
    return datetime.fromtimestamp(t,timezone.utc).isoformat()
def normalize(s):
    if not isinstance(s,str): raise ValueError()
    v=s.strip().lower()
    if not 5<=len(v)<=254 or v.count('@')!=1: raise ValueError()
    local,domain=v.split('@')
    if not re.fullmatch(r"[a-z0-9][a-z0-9._+%'-]{0,63}",local) or '..' in local or local.endswith('.'):raise ValueError()
    labels=domain.split('.')
    if len(labels)<2 or not re.fullmatch('[a-z]{2,63}',labels[-1]) or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',x) for x in labels):raise ValueError()
    return v
def smtp(cfg):
    ctx=ssl.create_default_context()
    if cfg['port']==465:
        s=smtplib.SMTP_SSL(cfg['host'],465,timeout=12,context=ctx)
    elif cfg['port']==587:
        s=smtplib.SMTP(cfg['host'],587,timeout=12)
        s.ehlo()
        s.starttls(context=ctx)
        s.ehlo()
    else: raise ValueError('SMTP must be TLS on port 465 or 587')
    try:s.login(cfg['user'],cfg['password'])
    except Exception:
        s.close()
        raise
    return s
def send(cfg,email,lang,action,challenge,is_code):
    sub=action=='subscribe'
    fa=lang=='fa'
    title=(('تأیید عضویت' if sub else 'تأیید لغو عضویت') if fa else ('Confirm your subscription' if sub else 'Confirm removal'))
    if fa:
        note='گزارش بازار و گاهی پیشنهادهای شرکا تا سه ایمیل در هفته. برای لغو عضویت در ربات از /unsubscribe استفاده کن.' if sub else 'با تأیید، عضویت این ایمیل لغو می‌شود.'
        prompt='فقط در گفت‌وگوی خصوصی خودت با @Onigama_bot این دستور را بفرست. کد را به هیچ‌کس نده.' if is_code else 'برای بررسی و تأیید، لینک زیر را باز کن.'
        footer='اعتبار ۱۵ دقیقه. اگر خودت درخواست نداده‌ای، این پیام را نادیده بگیر.'
    else:
        note=(POLICY+' Leave via /unsubscribe in @Onigama_bot.') if sub else 'Confirm to remove this email from the list.'
        prompt='Use this command only in your own private chat with @Onigama_bot. Never share the code.' if is_code else 'Review and confirm using this link.'
        footer='Valid for 15 minutes. If you did not ask for this, ignore this message.'
    m=EmailMessage()
    m['Subject']='Onigama FX | '+title
    m['From']='Onigama FX <'+cfg['sender']+'>'
    m['To']=email
    m['Date']=formatdate(localtime=False)
    m['Message-ID']=make_msgid(domain=cfg['sender'].split('@')[1])
    link='/confirm '+challenge if is_code else cfg['url']+'verify/'+challenge
    m.set_content('\n\n'.join((title,note,prompt,link,footer)))
    mail=smtp(cfg)
    try:mail.send_message(m)
    finally:mail.close()

def page(title,content):
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Onigama FX</title><body bgcolor="#0b1016" text="#f9f1dc" link="#ffcf72" vlink="#ffcf72"><main><br><h3>ONIGAMA FX</h3><hr><h1>{html.escape(title)}</h1>{content}<p><a href="/ofx/">Home / بازگشت</a> · <a href="/ofx/privacy">Privacy</a> · <a href="/ofx/unsubscribe">Unsubscribe</a></p></main></body></html>"""
def initialize(c):
    c.executescript("""
    PRAGMA journal_mode=WAL;
    PRAGMA secure_delete=ON;
    CREATE TABLE IF NOT EXISTS active(email TEXT PRIMARY KEY, source TEXT, lang TEXT, requested INTEGER, confirmed INTEGER, policy TEXT);
    CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY, email TEXT, source TEXT, lang TEXT, actor TEXT, action TEXT, created INTEGER, expires INTEGER, token TEXT, tries INTEGER DEFAULT 0, state TEXT DEFAULT 'queued', retry INTEGER DEFAULT 0, next INTEGER DEFAULT 0);
    CREATE UNIQUE INDEX IF NOT EXISTS actoridx ON pending(actor) WHERE actor!='';
    CREATE INDEX IF NOT EXISTS pending_time ON pending(expires);
    CREATE INDEX IF NOT EXISTS pending_token ON pending(token);
    CREATE TABLE IF NOT EXISTS limits(k TEXT PRIMARY KEY,n INTEGER,until INTEGER);
    CREATE TABLE IF NOT EXISTS totals(k TEXT PRIMARY KEY,n INTEGER);
    """)
class Store:
    def __init__(self,path,cfg):
        self.path=path
        self.cfg=cfg
        self.key=cfg['key'].encode()
        if len(self.key)<32:raise ValueError('Invalid secret')
        self.url=cfg.get('url','')
        self.lock=threading.RLock()
        self.c=sqlite3.connect(path,timeout=10,check_same_thread=False)
        self.c.row_factory=sqlite3.Row
        initialize(self.c)
        with self.c:
            self.clean()
            # Ambiguous delivery after a crash: keep the code valid, never resend blindly.
            self.c.execute("UPDATE pending SET state='uncertain' WHERE state='sending'")
        self.campaign=Campaign(self,smtp,normalize,now) if cfg.get('campaign') else None
    def secret(self,label):
        return hmac.new(self.key,label.encode(),hashlib.sha256).hexdigest()
    def clean(self):
        self.c.execute('DELETE FROM pending WHERE expires<=?',(now(),))
        self.c.execute('DELETE FROM limits WHERE until<=?',(now(),))
    def limit(self,tag,cap,duration):
        k=self.secret('limit:'+tag)
        self.c.execute('INSERT INTO limits VALUES (?,1,?) ON CONFLICT(k) DO UPDATE SET n=n+1',(k,now()+duration))
        return self.c.execute('SELECT n FROM limits WHERE k=?',(k,)).fetchone()[0]<=cap
    def add(self,key):
        self.c.execute('INSERT INTO totals VALUES(?,1) ON CONFLICT(k) DO UPDATE SET n=n+1',(key,))
    def stats(self):
        with self.lock,self.c:
            self.clean()
            count=lambda query:self.c.execute('SELECT count(*) FROM '+query).fetchone()[0]
            counters=dict(self.c.execute('SELECT k,n FROM totals'))
            return dict(active=count('active'),pending=count("pending WHERE action='subscribe'"),web=count("active WHERE source IN ('website_button','web')"),telegram=count("active WHERE source='telegram'"),unsubscribed=counters.get('unsubscribed',0),failed=counters.get('failed',0),mail_ready=bool(self.cfg.get('password')),campaign_ready=self.campaign is not None)
    def request(self,action,data,internal,ip):
        if action not in ('subscribe','unsubscribe') or not isinstance(data,dict):return 400
        if data.get('website'):return 202
        if action=='subscribe' and data.get('consent') is not True:return 400
        try:email=normalize(data.get('email'))
        except ValueError:return 400
        lang='fa' if data.get('lang')=='fa' else 'en'
        actor=''
        source='web'
        if internal:
            uid=str(data.get('actor',''))
            if not re.fullmatch('[1-9][0-9]{0,19}',uid):return 400
            actor=self.secret('telegram:'+uid)
            source='website_button' if data.get('source')=='website_button' else 'telegram'
        with self.lock,self.c:
            self.clean()
            if not self.cfg.get('password'):return 503
            if not self.limit('sender:'+(actor or ip),12,3600) or not self.limit('all',180,3600):return 429
            if not self.limit('addr:'+email+':'+action,3,3600):return 202
            if action=='unsubscribe' and not self.c.execute('SELECT 1 FROM active WHERE email=?',(email,)).fetchone():
                if actor:self.c.execute('DELETE FROM pending WHERE actor=?',(actor,))
                return 202
            if actor:
                prior=self.c.execute('SELECT email,action,created FROM pending WHERE actor=?',(actor,)).fetchone()
                if prior and prior['email']==email and prior['action']==action and now()-prior['created']<60:return 202
                self.c.execute('DELETE FROM pending WHERE actor=?',(actor,))
            else:
                if self.c.execute("SELECT 1 FROM pending WHERE email=? AND actor='' AND action=? AND created>?",(email,action,now()-60)).fetchone():return 202
            self.c.execute('INSERT INTO pending (id,email,source,lang,actor,action,created,expires) VALUES (?,?,?,?,?,?,?,?)',(secrets.token_hex(16),email,source,lang,actor,action,now(),now()+900))
            return 202
    def work(self,dispatch=send):
        with self.lock,self.c:
            self.clean()
            row=self.c.execute("SELECT * FROM pending WHERE state='queued' AND next<=? ORDER BY created LIMIT 1",(now(),)).fetchone()
            if not row:return False
            code=bool(row['actor'])
            token=f'{secrets.randbelow(100000000):08d}' if code else secrets.token_urlsafe(32)
            digest=self.secret('code:'+row['actor']+':'+token if code else 'link:'+token)
            self.c.execute("UPDATE pending SET token=?,state='sending' WHERE id=?",(digest,row['id']))
        try:dispatch(self.cfg,row['email'],row['lang'],row['action'],token,code)
        except Exception as exc:
            print('Mailer error:',type(exc).__name__,flush=True)
            with self.lock,self.c:
                if row['retry']>=2:
                    self.add('failed')
                    self.c.execute('DELETE FROM pending WHERE id=?',(row['id'],))
                else:self.c.execute("UPDATE pending SET state='queued',retry=retry+1,next=?,token=NULL WHERE id=?",(now()+60*(1+row['retry']),row['id']))
        else:
            with self.lock,self.c:self.c.execute("UPDATE pending SET state='sent' WHERE id=?",(row['id'],))
        return True
    def confirm(self,code,actor=None,readonly=False):
        if not isinstance(code,str):return None
        with self.lock,self.c:
            self.clean()
            if actor is not None:
                if not re.fullmatch('[1-9][0-9]{0,19}',str(actor)) or not re.fullmatch('[0-9]{8}',code):return None
                key=self.secret('telegram:'+str(actor))
                if not self.limit('verify:'+key,24,3600):return 'limited'
                row=self.c.execute("SELECT * FROM pending WHERE actor=? AND token IS NOT NULL",(key,)).fetchone()
                if not row or row['state']=='sending':return None
                if not hmac.compare_digest(row['token'],self.secret('code:'+key+':'+code)):
                    self.c.execute('UPDATE pending SET tries=tries+1 WHERE id=?',(row['id'],))
                    self.c.execute('DELETE FROM pending WHERE tries>=5')
                    return None
            else:
                if not re.fullmatch('[a-zA-Z0-9_-]{43}',code):return None
                row=self.c.execute("SELECT * FROM pending WHERE actor='' AND token=?",(self.secret('link:'+code),)).fetchone()
                if not row or row['state']=='sending':return None
            if readonly:return row['action']
            if row['action']=='subscribe':
                self.c.execute("INSERT OR IGNORE INTO active VALUES(?,?,?,?,?,?)",(row['email'],row['source'],row['lang'],row['created'],now(),VERSION))
                self.c.execute("DELETE FROM pending WHERE email=? AND action='subscribe'",(row['email'],))
            else:
                if self.c.execute('DELETE FROM active WHERE email=?',(row['email'],)).rowcount:self.add('unsubscribed')
                self.c.execute('DELETE FROM pending WHERE email=?',(row['email'],))
            return row['action']
    def loop(self):
        while True:
            try:time.sleep(.4 if self.work() else 1.5)
            except Exception as exc:
                print('Queue error:',type(exc).__name__,flush=True)
                time.sleep(5)

def make_app(db):
    from http import HTTPStatus
    landing=(BASE/'landing.html').read_text(encoding='utf-8')
    def csp(tag):
        return ' '.join("'sha256-"+base64.b64encode(hashlib.sha256(z.encode()).digest()).decode()+"'" for z in re.findall('<'+tag+'>(.*?)</'+tag+'>',landing,re.S))
    policy="default-src 'none'; script-src "+csp('script')+"; style-src "+csp('style')+"; connect-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    def app(env,start):
        def reply(code,value=None):
            typ='text/html' if isinstance(value,str) else 'application/json'
            body=(value if isinstance(value,str) else json.dumps(value or {})).encode()
            start(str(code)+' '+HTTPStatus(code).phrase,[('Content-Type',typ+'; charset=utf-8'),('Cache-Control','no-store'),('Referrer-Policy','strict-origin'),('X-Robots-Tag','noindex'),('X-Content-Type-Options','nosniff'),('Content-Security-Policy',policy),('Content-Length',str(len(body)))])
            return [body]
        path=env.get('PATH_INFO','')
        verb=env.get('REQUEST_METHOD','')
        internal=path.startswith('/internal/')
        if internal:
            if not hmac.compare_digest(env.get('HTTP_X_OFX_KEY','').encode('latin1'),db.key):return reply(404)
            if verb!='POST':return reply(405)
        else:
            if not db.url or not path.startswith('/ofx/'):return reply(404)
            stop_path=db.campaign and re.fullmatch(r"/ofx/stop/([A-Za-z0-9_-]{32})",path)
            if verb=='GET':
                if stop_path:
                    return reply(200,page('Unsubscribe / لغو عضویت','<form method="post"><button name="List-Unsubscribe" value="One-Click">Stop all OFX emails / لغو همهٔ ایمیل‌های OFX</button></form>'))
                if path=='/ofx/':return reply(200,landing)
                if path=='/ofx/privacy':return reply(200,page('Privacy / حریم خصوصی',
                    '<p>'+POLICY+' We keep your confirmed email address, language, source, consent version and timestamps until you unsubscribe. We use a mail provider for delivery. Unconfirmed requests expire after 15 minutes. A keyed hash prevents repeat promotional emails for seven days after sending. Removal clears the subscription, campaign progress and unsubscribe tokens. Anonymous send counts remain. Telegram receives messages you send to the bot. We do not sell the list.</p><p dir="rtl">عضویت اختیاری برای دریافت گزارش بازار و گاهی پیشنهادهای شرکا تا سه ایمیل در هفته است. ایمیل تأییدشده، زبان، منبع و زمان و نسخه رضایت تا لغو عضویت نگهداری می‌شود. درخواست تأییدنشده بعد از ۱۵ دقیقه منقضی می‌شود. برای جلوگیری از ارسال تکراری، هش کلیددار تا هفت روز پس از ارسال نگهداری می‌شود. با لغو، عضویت و سابقهٔ شخصی کمپین حذف می‌شود و آمار بدون نام باقی می‌ماند. ایمیل از طریق سرویس ارسال نامه پردازش می‌شود. مکالمه با ربات در تلگرام ثبت می‌شود. فهرست را نمی‌فروشیم.</p><p>Contact: '+html.escape(db.cfg['sender'])+'</p>'))
                if path=='/ofx/unsubscribe':return reply(200,page('Unsubscribe / لغو عضویت','<form method="post"><input required type="email" name="email" maxlength="254" placeholder="Email"><button>Send removal link / ارسال لینک لغو</button></form>'))
                if path.startswith('/ofx/verify/'):
                    intent=db.confirm(path[12:],readonly=True)
                    if not intent:return reply(410,page('Expired or used / منقضی یا استفاده شده',''))
                    label='Confirm subscription / تأیید عضویت' if intent=='subscribe' else 'Remove my address / لغو عضویت'
                    return reply(200,page(label,('<p>'+POLICY+'</p><p dir="rtl">گزارش بازار و گاهی پیشنهادهای شرکا، حداکثر سه ایمیل در هفته</p>' if intent=='subscribe' else '')+'<form method="post"><button name="accept" value="yes">'+label+'</button></form>'))
                return reply(404)
            if verb!='POST':return reply(405)
            if not stop_path and env.get('HTTP_ORIGIN')!=db.url.removesuffix('/ofx/'):return reply(403)
        try:
            n=int(env.get('CONTENT_LENGTH') or 0)
            if not 0<n<=2048:return reply(413)
            raw=env['wsgi.input'].read(n).decode()
            typ=env.get('CONTENT_TYPE','').split(';')[0]
            if not internal and typ=='application/x-www-form-urlencoded':
                payload=parse_qs(raw,max_num_fields=4)
                if stop_path and payload=={'List-Unsubscribe':['One-Click']}:
                    if not db.campaign.stop(stop_path.group(1)):
                        return reply(410,page('Expired or used / منقضی یا استفاده شده',''))
                    return reply(200,page('Unsubscribed / عضویت لغو شد',''))
                if path.startswith('/ofx/verify/') and payload.get('accept')==['yes']:
                    ok=db.confirm(path[12:])
                    if not ok:return reply(410,page('Expired or used / منقضی یا استفاده شده',''))
                    return reply(200,page('Subscribed / عضو شدید' if ok=='subscribe' else 'Unsubscribed / عضویت لغو شد',''))
                if path=='/ofx/unsubscribe':
                    rc=db.request('unsubscribe',{'email':payload['email'][0]},False,env.get('HTTP_X_REAL_IP','web'))
                    return reply(rc,page('Check your email if subscribed / اگر عضو هستید ایمیل را بررسی کنید' if rc==202 else 'Please try later / بعداً امتحان کنید',''))
                return reply(400)
            if typ!='application/json':return reply(415)
            data=json.loads(raw)
            if not isinstance(data,dict):return reply(400)
            if internal:
                if path=='/internal/campaign' and db.campaign:
                    return reply(200,db.campaign.control(data.get('action')))
                if path=='/internal/stop' and db.campaign:
                    return reply(200 if db.campaign.stop(data.get('token')) else 410)
                if path=='/internal/stats':return reply(200,db.stats())
                if path=='/internal/confirm':
                    result=db.confirm(data.get('code'),str(data.get('actor','')))
                    return reply(429 if result=='limited' else 200 if result else 400)
                if path in ('/internal/subscribe','/internal/unsubscribe'):return reply(db.request(path.split('/')[-1],data,True,''))
            elif path=='/ofx/api/subscribe':
                return reply(db.request('subscribe',data,False,env.get('HTTP_X_REAL_IP','web')))
            return reply(404)
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):return reply(400)
        except Exception:return reply(503)
    return app

def export(path,file):
    c=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
    writer=csv.writer(file)
    writer.writerow(['email','source','lang','requested_utc','confirmed_utc','consent_version','scope'])
    for email,src,lang,req,confirm,version in c.execute('SELECT email,source,lang,requested,confirmed,policy FROM active ORDER BY confirmed'):
        writer.writerow([normalize(email),src,lang,stamp(req),stamp(confirm),version,POLICY])

def main():
    os.umask(0o077)
    if sys.argv[1:]==['export']:
        if os.getuid()!=0 or sys.stdout.isatty():sys.exit('As root redirect export into a private file.')
        export('/var/lib/ofx-brief/contacts.db',sys.stdout)
        return
    cfg=json.loads((Path(os.environ['CREDENTIALS_DIRECTORY'])/'mailer').read_text())
    db=Store(Path(os.environ['STATE_DIRECTORY'])/'contacts.db',cfg)
    app=make_app(db)
    threading.Thread(target=db.loop,daemon=True).start()
    if db.campaign:threading.Thread(target=db.campaign.loop,daemon=True).start()
    if cfg.get('url'):
        from waitress import serve
        serve(app,host='127.0.0.1',port=18764,threads=4,max_request_body_size=4096,channel_timeout=12,expose_tracebacks=False)
    else:
        from wsgiref.simple_server import make_server,WSGIRequestHandler
        class Local(WSGIRequestHandler):
            def log_message(self,*args):pass
            def setup(self):
                super().setup()
                self.connection.settimeout(4)
        with make_server('127.0.0.1',18764,app,handler_class=Local) as http:http.serve_forever()
if __name__=='__main__':main()
