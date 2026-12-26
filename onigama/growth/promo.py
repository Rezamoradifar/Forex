"""Render one weekly Onigama FX educational email. No delivery or tracking."""
from html import escape
from urllib.parse import urlsplit


# Each entry pairs the English and Persian versions of the same lesson.
_LESSONS = (
    (("Which clock are you reading?",
      "A report can arrive now and still show an older quote. Look for the time attached to the price and the time zone. The email delivery time only tells you when the message arrived.",
      "Before comparing two prices, put both timestamps in the same time zone."),
     ("زمانِ قیمت را از کجا بخوانیم؟",
      "گزارشی که همین حالا می‌رسد ممکن است قیمت قدیمی‌تری را نشان دهد. زمان و منطقهٔ زمانی کنار قیمت را پیدا کنید. ساعت دریافت ایمیل فقط زمان رسیدن پیام را نشان می‌دهد.",
      "پیش از مقایسه، زمان هر دو قیمت را به یک منطقهٔ زمانی تبدیل کنید.")),
    (("The gap between two quotes",
      "The bid is the price a buyer offers. The ask is what a seller requests. Subtract the bid from the ask to find the spread. A chart that shows only the midpoint can hide that cost.",
      "On a quote screen, check whether the chart shows the bid, ask or midpoint."),
     ("فاصلهٔ دو قیمت",
      "خریدار یک قیمت پیشنهاد می‌دهد و فروشنده قیمت دیگری می‌خواهد. اختلاف این دو قیمت را اسپرد می‌نامند. نموداری که میانگین دو قیمت را نشان می‌دهد ممکن است این هزینه را پنهان کند.",
      "بررسی کنید نمودار قیمت پیشنهادی خریدار، قیمت درخواستی فروشنده یا میانگین آن‌ها را نشان می‌دهد.")),
    (("A candle with a long shadow",
      "A candle’s body spans the opening and closing prices. A long upper shadow means the price reached higher during the interval. The shadow alone cannot tell you what moved it there.",
      "Find a completed candle and compare its high with its closing price."),
     ("سایهٔ بلند یک کندل",
      "بدنهٔ کندل فاصلهٔ قیمت آغاز و پایان را نشان می‌دهد. سایهٔ بالایی بلند یعنی قیمت در آن بازه بالاتر رفته است. از روی سایه به‌تنهایی نمی‌توان دلیل این حرکت را فهمید.",
      "یک کندل بسته‌شده پیدا کنید و سقف آن را با قیمت پایانی مقایسه کنید.")),
    (("When a market reopens",
      "New information can arrive while a market is closed. If the next opening price differs from the previous close, the chart may show a gap. A line joining those points can make the move look continuous.",
      "Check the session boundaries before interpreting a sharp move."),
     ("وقتی بازار دوباره باز می‌شود",
      "ممکن است هنگام تعطیلی بازار خبری منتشر شود. اگر قیمت بازگشایی با قیمت پایانی قبلی فرق کند، روی نمودار شکاف دیده می‌شود. خطی که دو نقطه را به هم وصل می‌کند گاهی حرکت را پیوسته نشان می‌دهد.",
      "پیش از تفسیر یک حرکت تند، ساعت بسته شدن و بازگشایی بازار را بررسی کنید.")),
    (("Why the starting price matters",
      "A small price move can represent a large percentage change when the starting price is low. Divide the change by the starting price, then express the result as a percentage.",
      "Compare percentage changes over matching time windows."),
     ("چرا قیمت اولیه مهم است؟",
      "وقتی قیمت اولیه پایین باشد، حتی تغییر کوچک قیمت می‌تواند از نظر درصدی بزرگ باشد. اختلاف قیمت را بر قیمت اولیه تقسیم کنید و حاصل را به درصد بنویسید.",
      "تغییرات درصدی را در بازه‌های زمانی یکسان مقایسه کنید.")),
    (("Read the units before the price",
      "A gold quote per gram and a quote per troy ounce can describe the same market. They use different units, and the currencies may differ too. Comparing the figures directly can be misleading.",
      "Check the unit, currency and timestamp beside each price."),
     ("اول واحد را بخوانید، بعد قیمت را",
      "ممکن است دو قیمت طلا به یک بازار مربوط باشند و یکی بر حسب گرم و دیگری بر حسب اونس تروا باشد. حتی ارز دو قیمت هم ممکن است متفاوت باشد. مقایسهٔ مستقیم این اعداد گمراه‌کننده است.",
      "واحد، ارز و زمان ثبت هر قیمت را کنار هم بررسی کنید.")),
    (("When two charts move together",
      "Two markets can move in the same direction over a week and diverge over a month. The strength of their relationship depends on the period and how often you measure changes.",
      "Compare daily changes across two different periods before drawing a conclusion."),
     ("وقتی دو نمودار هم‌جهت‌اند",
      "ممکن است دو بازار در طول یک هفته هم‌جهت باشند و در یک ماه مسیر متفاوتی طی کنند. شدت این رابطه به بازهٔ زمانی و فاصلهٔ میان اندازه‌گیری‌ها بستگی دارد.",
      "پیش از نتیجه‌گیری، تغییرات روزانه را در دو بازهٔ متفاوت مقایسه کنید.")),
    (("What a price chart leaves out",
      "A chart shows how a quoted price changed. Commissions, financing charges and currency conversion can also affect an account balance. Each cost may appear on a separate line of a statement.",
      "Read the fee schedule alongside the price chart."),
     ("آنچه روی نمودار قیمت نمی‌بینید",
      "نمودار تغییرات قیمت اعلام‌شده را نشان می‌دهد. کارمزد، هزینهٔ تأمین مالی و تبدیل ارز هم می‌توانند بر موجودی حساب اثر بگذارند. هر هزینه ممکن است در ردیف جداگانه‌ای از صورت‌حساب ثبت شود.",
      "جدول هزینه‌ها را در کنار نمودار قیمت بخوانید.")),
)


def _url(value):
    """Make malformed input fail before a broken or unsafe email is queued."""
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or '\\' in value or any(c.isspace() or ord(c) < 32 for c in value)):
        raise ValueError("A valid HTTPS link is required")
    return value


def render(lang, edition, referral, unsubscribe, sender, address):
    """Return a subject and plain/HTML alternatives for one confirmed subscriber."""
    if type(edition) is not int or edition < 0:
        raise ValueError("Expected a nonnegative edition")
    referral, unsubscribe = _url(referral), _url(unsubscribe)
    sender, address = sender.strip(), address.strip()
    if not sender or not address or '\r' in sender or '\n' in sender:
        raise ValueError("Missing or invalid sender identity")
    fa = lang == 'fa'
    title, lesson, check = _LESSONS[edition % len(_LESSONS)][int(fa)]
    if fa:
        code, direction, align, other = "fa", "rtl", "right", "left"
        ad, section = "تبلیغات", "درس هفتگی بازار"
        subject = f"[تبلیغات] Onigama FX | {title}"
        disclosure = "اگر از طریق این لینک در Oro Capital ثبت‌نام یا معامله کنید، ممکن است Onigama FX کمیسیون دریافت کند."
        risk = "قراردادهای مابه‌التفاوت (CFD) اهرمی‌اند و خطر بالای از دست دادن سرمایه دارند. این مطلب آموزشی است و سودی تضمین نمی‌شود."
        partner, leave = "لینک معرفی Oro Capital", "لغو عضویت"
        reason = "این ایمیل را به‌دلیل تأیید عضویت در خبرنامهٔ Onigama FX دریافت کرده‌اید."
    else:
        code, direction, align, other = "en", "ltr", "left", "right"
        ad, section = "Advertisement", "Weekly market lesson"
        subject = f"[Ad] Onigama FX | {title}"
        disclosure = "Onigama FX may receive a commission from Oro Capital if you register or trade through this link."
        risk = "CFDs are leveraged and carry a high risk of losing money. For education only. Returns are never guaranteed."
        partner, leave = "Oro Capital referral link", "Unsubscribe"
        reason = "You confirmed your subscription to the Onigama FX newsletter."
    plain = f"{ad} • Onigama FX\n\n{title}\n{lesson}\n\n{check}\n\n{risk}\n{disclosure}\n{partner}\n{referral}\n\n{reason}\n{leave}\n{unsubscribe}\n\nOnigama FX\n{sender}\n{address}"
    if len(plain) > 1150:
        plain = plain.replace(reason + '\n', '').replace(check + '\n\n', '')
    if len(plain) > 1150:
        raise ValueError("Email metadata too long for the plain-text version")
    r, u, s, a = map(escape, (referral, unsubscribe, sender, address))
    a = '<br>'.join(a.splitlines())
    font = "Tahoma,Arial,sans-serif" if fa else "Arial,Helvetica,sans-serif"
    html = f"""<!doctype html>
<html lang="{code}" dir="{direction}"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(subject)}</title>
<style>@media only screen and (max-width:500px){{.pad{{padding:22px 18px !important}}.headline{{font-size:26px !important}}}}</style>
</head><body style="margin:0;background:#e8ecf1;color:#182531;font-family:{font}">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#e8ecf1">
<tr><td align="center" style="padding:16px 8px">
<table role="presentation" width="100%" dir="{direction}" cellpadding="0" cellspacing="0" border="0" bgcolor="#ffffff" style="max-width:580px;font-family:{font}">
<tr><td bgcolor="#0e1821" class="pad" style="padding:23px 32px;border-bottom:3px solid #deb56d">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>
<td align="{align}" style="color:#ffffff;font:bold 16px Arial,sans-serif;letter-spacing:1px"><span dir="ltr">ONIGAMA <span style="color:#edcc8c">FX</span></span></td>
<td align="{other}" style="color:#edcc8c;font-size:13px;font-weight:bold">{ad}</td></tr></table></td></tr>
<tr><td align="{align}" class="pad" style="padding:30px 32px;color:#182531">
<p style="margin:0 0 10px;color:#81560e;font-size:14px;font-weight:bold">{section}</p>
<h1 class="headline" style="margin:0 0 16px;font-size:31px;line-height:1.35">{title}</h1>
<p style="margin:0 0 18px;font-size:17px;line-height:1.7">{lesson}</p>
<p style="margin:0;background:#f8f2e7;border-{align}:3px solid #bc892d;padding:16px;font-size:16px;line-height:1.6">{check}</p>
</td></tr>
<tr><td align="{align}" class="pad" style="padding:22px 32px;border-top:1px solid #d5dce2;color:#253440;font-size:15px;line-height:1.65">
<p style="margin:0 0 12px"><strong>{risk}</strong></p>
<p style="margin:0 0 6px">{disclosure}</p>
<a style="color:#175575;text-decoration:underline" href="{r}">{partner}</a>
</td></tr>
<tr><td align="{align}" class="pad" bgcolor="#f4f6f8" style="padding:24px 32px;color:#394958;font-size:14px;line-height:1.65;overflow-wrap:anywhere">
<p style="margin:0 0 9px">{reason}</p>
<a style="color:#113f59;font-size:17px;font-weight:bold;text-decoration:underline" href="{u}">{leave}</a>
<p style="margin:20px 0 0" dir="ltr"><strong>Onigama FX</strong><br><span style="word-break:break-all">{s}</span></p>
<p style="margin:0">{a}</p>
</td></tr></table>
</td></tr></table></body></html>"""
    return subject, plain, html
