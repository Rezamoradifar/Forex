"""One weekly Oro lesson per consented subscriber. No list ingestion or tracking."""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import re
import secrets
import smtplib
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from promo import render

try:
    TEHRAN = ZoneInfo("Asia/Tehran")
except ZoneInfoNotFoundError:
    TEHRAN = timezone(timedelta(hours=3, minutes=30))

WEEK = 7 * 86400
MAX_DAILY = 100
LESSONS = 8
TELEGRAM = "https://t.me/Onigama_bot?start=stop_"
REFERRAL = re.compile(r"https://my\.orocapitalgroup\.com/rx\?ca=[a-zA-Z0-9._~?=/%+&-]{1,140}")
# This policy explicitly covers partner offers. New scopes require review.
CONSENT = """a.policy='ofx-email-v1' AND a.source IN ('telegram','website_button','web')
    AND a.lang IN ('fa','en') AND a.requested>0 AND a.confirmed>=a.requested
    AND a.confirmed-a.requested<900 AND a.confirmed<=:t AND valid_address(a.email)=1
    AND NOT EXISTS (SELECT 1 FROM pending p WHERE p.email=a.email
                    AND p.action='unsubscribe' AND p.expires>:t)"""
READY = """ FROM active a JOIN promo_progress q ON q.email=a.email AND q.confirmed=a.confirmed
    WHERE q.state='ready' AND q.edition<8 AND """ + CONSENT

def window(t, following=False):
    dt = datetime.fromtimestamp(t, TEHRAN)
    start = dt.replace(hour=11, minute=0, second=0, microsecond=0)
    if following:
        return int((start + timedelta(days=int(dt >= start))).timestamp())
    if dt.hour >= 18:
        start += timedelta(days=1)
    return max(t, int(start.timestamp()))

def check_config(cfg):
    opt = cfg["campaign"]
    if not REFERRAL.fullmatch(opt["referral"]):
        raise ValueError("Invalid Oro referral link")
    if not 8 <= len(opt["address"]) <= 190 or not opt["address"].isprintable():
        raise ValueError("Invalid public mailing address")
    if type(opt["enabled"]) is not bool or not opt["revision"]:
        raise ValueError("Invalid campaign setup")
    stop = (cfg.get("url") + "stop/" if cfg.get("url") else TELEGRAM) + "x"*32
    for lang in ("fa", "en"):
        for edition in range(LESSONS):
            render(lang, edition, opt["referral"], stop, cfg["sender"], opt["address"])

class Campaign:
    def __init__(self, db, smtp, normalize, clock):
        self.db, self.smtp, self.clock = db, smtp, clock
        self.c, self.cfg = db.c, db.cfg
        self.opt = db.cfg["campaign"]
        check_config(db.cfg)
        def valid(email):
            try:
                return int(normalize(email) == email)
            except ValueError:
                return 0
        self.c.create_function("valid_address", 1, valid)
        self.c.executescript("""
        CREATE TABLE IF NOT EXISTS promo_control(id INTEGER PRIMARY KEY, revision TEXT,
                enabled INTEGER, start INTEGER);
        CREATE TABLE IF NOT EXISTS promo_progress(email TEXT PRIMARY KEY, confirmed INTEGER,
                edition INTEGER, due INTEGER, state TEXT, ticket TEXT);
        CREATE INDEX IF NOT EXISTS promo_due ON promo_progress(state,due);
        CREATE INDEX IF NOT EXISTS pending_action ON pending(email,action);
        CREATE TABLE IF NOT EXISTS promo_tokens(digest TEXT PRIMARY KEY, email TEXT, confirmed INTEGER);
        CREATE INDEX IF NOT EXISTS promo_email ON promo_tokens(email);
        CREATE TABLE IF NOT EXISTS promo_events(ticket TEXT PRIMARY KEY, stamp INTEGER, state TEXT);
        CREATE INDEX IF NOT EXISTS promo_stamp ON promo_events(stamp);
        CREATE TABLE IF NOT EXISTS promo_recent(tag TEXT PRIMARY KEY, until INTEGER);
        CREATE TRIGGER IF NOT EXISTS promo_erase AFTER DELETE ON active BEGIN
            DELETE FROM promo_progress WHERE email=OLD.email;
            DELETE FROM promo_tokens WHERE email=OLD.email;
        END;
        """)
        with db.lock, self.c:
            # One service process. Never replay a message in flight before a crash.
            for table in ("promo_progress", "promo_events"):
                self.c.execute("UPDATE "+table+" SET state='uncertain' WHERE state='sending'")
            self.c.execute("""INSERT INTO promo_control VALUES (1,?,?,?)
                ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,enabled=excluded.enabled,
                start=excluded.start WHERE revision<>excluded.revision""",
                (self.opt["revision"], self.opt["enabled"], window(clock(), True)))

    def sync(self, t):
        self.c.execute("DELETE FROM promo_recent WHERE until<=?", (t,))
        rows = self.c.execute("""SELECT a.email,a.confirmed FROM active a
                WHERE NOT EXISTS (SELECT 1 FROM promo_progress q WHERE q.email=a.email)
                AND """ + CONSENT, {"t": t}).fetchall()
        for email, confirmed in rows:
            same = self.c.execute("SELECT until FROM promo_recent WHERE tag=?",
                                  (self.db.secret("weekly:"+email),)).fetchone()
            due = max(window(confirmed, True), same[0] if same else 0)
            self.c.execute("INSERT INTO promo_progress VALUES (?,?,0,?,'ready',NULL)",
                           (email, confirmed, due))

    def schedule(self, t):
        info = self.c.execute("SELECT enabled,start FROM promo_control WHERE id=1").fetchone()
        if not info["enabled"]:
            return None
        midnight = datetime.fromtimestamp(t, TEHRAN).replace(hour=0, minute=0, second=0, microsecond=0)
        count, last = self.c.execute("SELECT count(*), max(stamp) FROM promo_events WHERE stamp>=?",
                                     (int(midnight.timestamp()),)).fetchone()
        future = max(t, info["start"], (last or 0) + 60)
        if count >= MAX_DAILY:
            future = max(future, int((midnight + timedelta(days=1)).timestamp()))
        return window(future)

    def control(self, action):
        t = self.clock()
        with self.db.lock, self.c:
            if action == "pause":
                self.c.execute("UPDATE promo_control SET enabled=0")
            elif action == "resume":
                self.c.execute("UPDATE promo_control SET enabled=1,start=? WHERE enabled=0",
                               (window(t, True),))
            elif action not in ("status", "preview"):
                raise ValueError()
            self.sync(t)
            count, due = self.c.execute("SELECT count(*),min(q.due)" + READY, {"t": t}).fetchone()
            totals = dict(self.c.execute("SELECT state,count(*) FROM promo_events GROUP BY state"))
            turn = self.schedule(t)
            next_run = "paused" if turn is None else "—"
            if due is not None and turn is not None:
                next_run = datetime.fromtimestamp(window(max(due,turn)), TEHRAN).strftime("%Y-%m-%d %H:%M")
            result = dict(enabled=turn is not None, eligible=count, next=next_run,
                          sent=totals.get("sent",0), failed=totals.get("failed",0),
                          uncertain=totals.get("uncertain",0))
            if action == "preview":
                row = self.c.execute("SELECT q.edition" + READY +
                      " ORDER BY q.due,a.email LIMIT 1", {"t": t}).fetchone()
                index = row[0] if row else 0
                parts = []
                for lang in ("en", "fa"):
                    subject, body, _ = render(lang,index,self.opt["referral"],
                        "https://example.invalid/leave","Onigama FX","[Business address]")
                    parts.append(subject + "\n" + body.replace("https://example.invalid/leave","[Unsubscribe]"))
                result["preview"] = "\n\n".join(parts)
            return result

    def stop(self, token):
        if not isinstance(token,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{32}", token):
            return False
        with self.db.lock, self.c:
            row = self.c.execute("""SELECT a.email FROM active a JOIN promo_tokens u
                ON u.email=a.email AND u.confirmed=a.confirmed WHERE u.digest=?""",
                (self.db.secret("stop:"+token),)).fetchone()
            if not row:
                return False
            self.c.execute("DELETE FROM pending WHERE email=?", (row[0],))
            self.c.execute("DELETE FROM active WHERE email=?", (row[0],))
            self.db.add("unsubscribed")
            return True

    def message(self, row, token):
        sender = self.cfg["sender"]
        stop = (self.db.url+"stop/" if self.db.url else TELEGRAM) + token
        title, plain, rich = render(row["lang"], row["edition"], self.opt["referral"],
                                    stop, sender, self.opt["address"])
        m = EmailMessage()
        m["Subject"], m["From"], m["To"] = title, "Onigama FX <"+sender+">", row["email"]
        m["Date"] = formatdate(self.clock())
        m["Message-ID"] = make_msgid(domain=sender.split("@")[1])
        if self.db.url:
            m["List-Unsubscribe"] = "<"+stop+">"
            m["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        m.set_content(plain)
        m.add_alternative(rich, subtype="html")
        return m

    def candidate(self, t):
        if self.schedule(t) != t:
            return None
        return self.c.execute("SELECT a.email,a.lang,a.confirmed,q.edition" + READY +
            " AND q.due<=:t ORDER BY q.due,a.email LIMIT 1", {"t": t}).fetchone()

    def work(self):
        with self.db.lock, self.c:
            t = self.clock()
            self.c.execute("DELETE FROM promo_recent WHERE until<=?", (t,))
            if self.schedule(t) != t:
                return False
            self.sync(t)
            row = self.candidate(t)
            if not row:
                return False
        # The SMTP handshake may take seconds. Never hold the signup lock over network I/O.
        try:
            client = self.smtp(self.cfg)
        except Exception as exc:
            with self.db.lock, self.c:
                self.c.execute("UPDATE promo_control SET enabled=0")
            print("Campaign paused during SMTP login", type(exc).__name__, flush=True)
            return False
        try:
            token = secrets.token_urlsafe(24)
            ticket = secrets.token_hex(16)
            msg = self.message(row, token)
            with self.db.lock, self.c:
                t = self.clock()
                if self.candidate(t) != row:
                    return False
                # A durable reservation before touching SMTP prevents replays on restart.
                self.c.execute("INSERT INTO promo_events VALUES (?,?,'sending')", (ticket,t))
                self.c.execute("UPDATE promo_progress SET state='sending',ticket=? WHERE email=?",
                               (ticket,row["email"]))
                self.c.execute("INSERT INTO promo_tokens VALUES (?,?,?)",
                    (self.db.secret("stop:"+token),row["email"],row["confirmed"]))
                self.c.execute("INSERT OR REPLACE INTO promo_recent VALUES (?,?)",
                    (self.db.secret("weekly:"+row["email"]),t+WEEK))
            pause = False
            try:
                refused = client.send_message(msg)
                state = "failed" if refused else "sent"
            except smtplib.SMTPRecipientsRefused:
                state = "failed"
            except smtplib.SMTPResponseException:
                state, pause = "failed", True
            except Exception:
                state, pause = "uncertain", True
            with self.db.lock, self.c:
                ended = max(t,self.clock())
                self.c.execute("UPDATE promo_events SET state=?,stamp=? WHERE ticket=?",(state,ended,ticket))
                self.c.execute("UPDATE promo_recent SET until=? WHERE tag=?",
                               (ended+WEEK,self.db.secret("weekly:"+row["email"])))
                if state == "sent":
                    self.c.execute("""UPDATE promo_progress SET edition=edition+1,due=?,ticket=NULL,
                        state=CASE WHEN edition+1>=? THEN 'done' ELSE 'ready' END WHERE ticket=?""",
                        (ended+WEEK,LESSONS,ticket))
                else:
                    self.c.execute("UPDATE promo_progress SET state=? WHERE ticket=?", (state,ticket))
                if pause:
                    self.c.execute("UPDATE promo_control SET enabled=0")
            return True
        finally:
            client.close()

    def loop(self):
        # Let the installer finish its readiness checks before any campaign traffic.
        time.sleep(240)
        while True:
            try:
                self.work()
            except Exception as exc:
                print("Campaign worker error",type(exc).__name__,flush=True)
            time.sleep(20)
