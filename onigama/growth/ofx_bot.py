"""Private opt-in interface for OFX. Call handle before the existing inbox."""
import json
import os
import re
import time
from http.client import HTTPConnection
from urllib.parse import urlsplit

# No email addresses are retained in these short-lived prompts.
_prompts = {}
_TTL = 300
_MAX_PROMPTS = 2048
_CAMPAIGN = {"/campaign": "status", "/campaignpause": "pause",
             "/campaignresume": "resume", "/campaignpreview": "preview"}


def _post(action, body):
    """Call only the loopback API. No redirects, proxies or logs."""
    key = os.environ.get("OFX_LEADS_KEY", "")
    if not key:
        try:
            with open(os.path.join(os.environ['CREDENTIALS_DIRECTORY'],'ofxkey')) as f:
                key=f.read().strip()
        except (OSError, KeyError):
            return 503, {}
    conn = HTTPConnection("127.0.0.1", 18764, timeout=4)
    try:
        conn.request("POST", "/internal/" + action, json.dumps(body).encode(),
                     {"Content-Type": "application/json", "X-OFX-Key": key})
        with conn.getresponse() as r:
            if action in ("confirm", "stop"):
                return r.status, {}
            if action not in ("stats", "campaign") or r.status != 200:
                return r.status, {}
            # A bilingual preview can exceed 4 KiB when JSON-escaped.
            raw = r.read(40961 if action == "campaign" else 4097)
            if len(raw) > 40960:
                return 503, {}
            data = json.loads(raw)
            if isinstance(data, dict):
                return 200, data
    except Exception:
        pass
    finally:
        conn.close()
    return 503, {}


def _public_url():
    try:
        url = os.environ.get("OFX_LEADS_URL", "").strip()
        p = urlsplit(url)
        if p.scheme == "https" and p.hostname and not (p.username or p.password or p.query or p.fragment):
            return url.rstrip("/") + "/"
    except ValueError:
        pass
    return ""


def handle(msg, now, owner, api):
    """Return True only for private newsletter actions, before sponsor handling."""
    parts = (msg.get("text") or "").strip().split(maxsplit=1)
    if not parts:
        return False
    cmd = parts[0].lower().removesuffix("@onigama_bot")
    arg = parts[1].strip() if len(parts) == 2 else ""
    stop_link = cmd == "/start" and arg.startswith("stop_")
    sender, chat = msg.get("from") or {}, msg.get("chat") or {}
    uid = sender.get("id")
    if (chat.get("type") != "private" or type(uid) is not int or uid <= 0
            or uid != chat.get("id") or sender.get("is_bot") is not False
            or any(msg.get(k) for k in ("forward_origin", "forward_date", "via_bot",
                                         "sender_chat", "business_connection_id", "is_automatic_forward"))
            or type(msg.get("date")) is not int or not -30 <= now.timestamp() - msg["date"] <= 300):
        # Never pass a removal link on to the general inbox in an unsafe chat.
        return stop_link

    clock = time.monotonic()
    while _prompts:
        first = next(iter(_prompts))
        if _prompts[first][0] > clock and len(_prompts) <= _MAX_PROMPTS:
            break
        del _prompts[first]
    old = _prompts.get(uid)
    if old and old[0] <= clock:
        _prompts.pop(uid)
        old = None
    step = old[1] if old else ""
    lang = old[2] if old else ("fa" if (sender.get("language_code") or "").startswith("fa") else "en")
    source = old[3] if old else "telegram"
    if cmd == "/start" and arg in {"brief", "brief_fa", "brief_en", "sitebrief", "sitebrief_fa", "sitebrief_en"}:
        source = "website_button" if arg.startswith("site") else "telegram"
        cmd, arg = "/" + arg.removeprefix("site"), ""
    if cmd in ("/brief_fa", "/brief_en"):
        lang = cmd[-2:]
        cmd = "/brief"
    if cmd == "/cancel" and old:
        cmd = "/cancelbrief"
    if not stop_link and cmd not in _CAMPAIGN and cmd not in {"/brief", "/privacy", "/subscribe", "/unsubscribe", "/leads", "/cancelbrief", "/confirm"}:
        if cmd.startswith("/"):
            _prompts.pop(uid, None)
            return False
        if step not in ("subscribe", "unsubscribe") or len(parts) != 1 or "@" not in parts[0]:
            return False
        cmd, arg = "/" + step, parts[0]

    def remember(state, ttl=_TTL):
        _prompts.pop(uid, None)
        if len(_prompts) >= _MAX_PROMPTS:
            del _prompts[next(iter(_prompts))]
        _prompts[uid] = (clock + ttl, state, lang, source)

    def tr(en, fa):
        return fa if lang == "fa" else en

    def reply(text, links=False):
        kwargs = {}
        url = _public_url()
        if links and url:
            kwargs["reply_markup"] = {"inline_keyboard": [[
                {"text": tr("Web signup", "عضویت در سایت"), "url": url},
                {"text": tr("Privacy", "حریم خصوصی"), "url": url + "privacy"},
            ]]}
        api("sendMessage", chat_id=uid, text=text, protect_content=True,
            link_preview_options={"is_disabled": True}, **kwargs)
        return True

    if cmd == "/cancelbrief":
        _prompts.pop(uid, None)
        return reply(tr("Prompt closed. Use /unsubscribe to leave the email list.",
                        "درخواست بسته شد. برای لغو عضویت ایمیلی از /unsubscribe استفاده کن."))

    unavailable = tr("Email service unavailable. Please try again later.",
                     "سرویس ایمیل در دسترس نیست. لطفاً بعداً دوباره تلاش کن.")
    limited = tr("Too many requests. Try again later.", "درخواست‌ها زیاد است. بعداً امتحان کن.")
    if stop_link:
        _prompts.pop(uid, None)
        token = arg[5:]
        invalid = tr("This link is invalid, expired or already used. Request a new code with /unsubscribe.",
                     "لینک نامعتبر، منقضی یا قبلاً استفاده شده است. برای کد جدید /unsubscribe را بزن.")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{32}", token):
            return reply(invalid)
        status, _ = _post("stop", {"token": token})
        if status == 200:
            return reply(tr("Your Onigama FX email subscription has been cancelled.",
                            "عضویت ایمیلی Onigama FX لغو شد."))
        return reply(invalid if status == 410 else unavailable)
    if cmd in _CAMPAIGN:
        if uid != owner:
            return True
        if arg:
            return reply(tr("Use this command without arguments.", "این دستور را بدون متن اضافی بفرست."))
        action = _CAMPAIGN[cmd]
        status, data = _post("campaign", {"action": action})
        if status != 200 or not isinstance(data, dict):
            return reply(limited if status == 429 else unavailable)
        fields = ("eligible", "sent", "failed", "uncertain")
        upcoming = data.get("next")
        preview = data.get("preview") if action == "preview" else ""
        if (type(data.get("enabled")) is not bool
                or any(type(data.get(k)) is not int or data[k] < 0 for k in fields)
                or not isinstance(upcoming, str) or not 1 <= len(upcoming) <= 100
                or not upcoming.isprintable() or not isinstance(preview, str)
                or len(preview) > 2700 or (action == "preview" and not preview.strip())):
            return reply(unavailable)
        # Never pass arbitrary response fields, contact details or tokens to Telegram.
        if re.search(r"[^\s@]+@[^\s@]+|\b(?:password|authorization|api[_-]?key|token)\s*[:=]|"
                     r"\bBearer\s+|\d{6,}:[\w-]{25,}|[A-Za-z0-9_-]{48,}",
                     upcoming + "\n" + preview, re.I):
            return reply(unavailable)
        labels = tr(("Eligible", "Sent", "Failed", "Unknown delivery"),
                    ("واجد شرایط", "ارسال‌شده", "ناموفق", "وضعیت ارسال نامشخص"))
        lines = [tr("OFX • Email campaign", "کمپین ایمیلی OFX"),
                 tr("Enabled", "فعال") if data["enabled"] else tr("Paused", "متوقف")]
        lines.extend(f"{label}  {data[k]}" for label, k in zip(labels, fields))
        lines.append(tr("Next (Tehran)  ", "نوبت بعدی (تهران)  ") + upcoming)
        if preview:
            lines.extend(["", tr("Preview only • No email sent", "پیش‌نمایش • ایمیلی ارسال نشد"), preview])
        elif action == "status":
            lines.extend(["", "/campaignpreview", "/campaignpause" if data["enabled"] else "/campaignresume"])
        return reply("\n".join(lines))
    if cmd == "/confirm":
        code = arg.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        if not (len(code) == 8 and code.isascii() and code.isdigit()):
            return reply(tr("Use /confirm followed by the 8-digit OFX email code.",
                            "بعد از /confirm کد ۸ رقمی ایمیل OFX را وارد کن."))
        status, _ = _post("confirm", {"actor": str(uid), "code": code})
        if status == 200:
            _prompts.pop(uid, None)
            return reply(tr("Your email request was confirmed.", "درخواست ایمیلی‌ات تأیید شد."))
        if status == 400:
            return reply(tr("Invalid or expired code. Check your OFX email or request a new code.",
                            "کد اشتباه یا منقضی شده. ایمیل OFX را بررسی کن یا کد جدید بگیر."))
        return reply(limited if status == 429 else unavailable)
    if cmd == "/leads":
        if uid != owner:
            return True
        status, data = _post("stats", {})
        fields = ("active", "pending", "unsubscribed", "web", "telegram", "failed")
        if (status != 200 or type(data.get("mail_ready")) is not bool
                or any(type(data.get(k)) is not int or data[k] < 0 for k in fields)):
            return reply(unavailable)
        labels = tr(("Confirmed", "Pending", "Unsubscribed", "Active from web",
                     "Active from Telegram", "Failed"),
                    ("تأییدشده", "در انتظار", "لغوشده", "فعال از سایت", "فعال از تلگرام", "ناموفق"))
        lines = [tr("OFX • Email subscriptions", "عضویت ایمیلی OFX")]
        lines.extend(f"{label}  {data[k]}" for label, k in zip(labels, fields))
        lines.append(tr("Mailer configured", "ارسال ایمیل تنظیم شده") if data["mail_ready"]
                     else tr("Mailer needs setup", "ارسال ایمیل نیاز به تنظیم دارد"))
        return reply("\n".join(lines))

    privacy = tr("OFX uses your email, language and signup source to manage this newsletter. "
                 "Your chat ID briefly links the email code to this chat. The service stores its hash. To limit repeat offers we keep a keyed email hash for seven days after sending. "
                 "Messages remain in Telegram. Confirm /unsubscribe to stop emails. Never send passwords or login codes.",
                 "سرویس خبرنامه OFX از ایمیل، زبان و مبدأ عضویت استفاده می‌کند. شناسه گفت‌وگو موقتاً برای اتصال کد به همین چت استفاده می‌شود و هش آن در سرویس ذخیره می‌شود. برای جلوگیری از ارسال تکراری، هش کلیددار ایمیل تا هفت روز پس از ارسال نگهداری می‌شود. پیام‌ها در تلگرام می‌مانند. با تأیید /unsubscribe ارسال ایمیل متوقف می‌شود. رمز یا کد ورود نفرست.")
    if cmd == "/privacy":
        return reply(privacy, True)
    consent = tr("Optional • Onigama FX market updates and occasional partner offers by email, "
                 "up to 3 per week. Confirm by email to join. Leave anytime with /unsubscribe.",
                 "عضویت اختیاری برای دریافت گزارش بازار Onigama FX و گاهی پیشنهادهای شرکا، حداکثر ۳ ایمیل در هفته. عضویت با تأیید ایمیل فعال می‌شود. برای لغو از /unsubscribe استفاده کن.")
    enter = tr("If you agree, reply with only your own email in the next 5 minutes. /cancelbrief to cancel.",
               "اگر موافقی، تا ۵ دقیقه فقط ایمیل خودت را بفرست. برای انصراف /cancelbrief را بزن.")
    if cmd == "/brief":
        remember("notice")
        return reply("\n\n".join([consent, tr("To agree, tap /subscribe", "برای موافقت /subscribe را بزن."),
                                 privacy, "/brief_fa  ·  /brief_en"]), True)
    if cmd == "/subscribe" and (not arg or step not in ("notice", "subscribe")):
        remember("subscribe")
        return reply("\n\n".join([consent, enter, privacy]), True)
    if cmd == "/unsubscribe" and not arg:
        remember("unsubscribe")
        return reply(tr("Reply with your email within 5 minutes to request a removal code. /cancelbrief to cancel.",
                        "برای دریافت کد لغو عضویت، تا ۵ دقیقه ایمیل خودت را بفرست. برای انصراف /cancelbrief را بزن."), True)

    action = cmd[1:]
    body = {"lang": lang, "email": arg, "source": source, "actor": str(uid)}
    if action == "subscribe":
        body["consent"] = True
    if len(arg) > 254 or arg.count("@") != 1 or any(c.isspace() for c in arg):
        code = 400
    else:
        code, _ = _post(action, body)
    if code == 400:
        remember(action)
        return reply(tr("Check the email format and try again. /cancelbrief to cancel.",
                        "قالب ایمیل را بررسی و دوباره امتحان کن. برای انصراف /cancelbrief را بزن."))
    if code == 429:
        return reply(limited)
    if code != 202:
        return reply(unavailable, True)
    remember("confirm", 900)
    title = tr("Email removal request", "درخواست لغو عضویت") if action == "unsubscribe" else tr("Email subscription request", "درخواست عضویت")
    return reply(title + "\n" + tr(
        "Check your inbox and spam folder. If eligible, use your 8-digit OFX email code within 15 minutes in this same private chat. Replace the example digits below.\n/confirm 12345678",
        "ایمیل و پوشه هرزنامه را بررسی کن. اگر کد ۸ رقمی OFX دریافت کردی، تا ۱۵ دقیقه در همین چت خصوصی آن را به جای ارقام نمونه بفرست.\n/confirm 12345678"))
