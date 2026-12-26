"""One-time educational posts for Onigama FX. Run on the OFX host."""
import json, os, urllib.request, urllib.error, sys, fcntl
from pathlib import Path
from urllib.parse import urlencode

posts = [
"""<b>OFX • How to read the seven-market board</b>

Gold, silver, oil, Bitcoin, Ether, the Dow and the Nasdaq-100 share one screen.

<b>Start with the count.</b> If you see 4 up, 2 down and 0 flat with 6/7 available, one market has no usable change figure. It doesn't count as flat.

<b>Then check the clock.</b> The Tehran time on the snapshot tells you when the report was collected. Individual prices may be older.

#OnigamaFX #MarketBrief""",
"""<b>OFX • Does this count as a breakout?</b>

Imagine the highest price of the previous 20 hourly candles was 100. The next candle trades at 102 but closes at 99.

<b>Did it break above the range?</b>
<tg-spoiler>No. Radar checks the closing price. A close at 100 would also stay inside the range. A close at 101 would qualify.</tg-spoiler>

These numbers are hypothetical. A breakout describes a past move and does not predict the next candle.

#OnigamaFX #ChartQuiz"""]
class Strict(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None
def api(method,**kw):
    try:
        with urllib.request.build_opener(Strict()).open('https://api.telegram.org/bot'+token+'/'+method,urlencode(kw).encode(),timeout=20) as res:
            data=json.load(res)
        if data['ok']:return data['result']
    except urllib.error.HTTPError as e:
        sys.exit(method+' HTTP '+str(e.code)+'; check the channel before retrying.')
    except Exception:pass
    sys.exit(method+' unconfirmed. Check channel.')
def publish(path):
    bot=api('getMe')
    chat=api('getChat',chat_id='@onigamaforex')
    if bot.get('username','').lower()!='onigama_bot' or chat.get('username','').lower()!='onigamaforex' or chat.get('type')!='channel':sys.exit('Wrong destination or bot')
    member=api('getChatMember',chat_id=chat['id'],user_id=bot['id'])
    if member.get('can_post_messages') is not True:sys.exit('Missing post permission')
    print('Verified @onigamaforex')
    with (path/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        for i,body in enumerate(posts,1):
            record=path/str(i)
            if not record.exists():
                with record.open('x') as out:
                    out.write('pending');out.flush();os.fsync(out.fileno())
                msg=api('sendMessage',chat_id=chat['id'],text=body,parse_mode='HTML',disable_notification='true')
                if msg['chat']['id']!=chat['id'] or not msg.get('message_id'):sys.exit('Check delivery')
                tmp=path/'result'
                tmp.write_text(str(msg['message_id']))
                tmp.replace(record)
            mid=record.read_text()
            if not mid.isdigit():sys.exit('Post '+str(i)+' unconfirmed; automatic retry blocked. Check Telegram.')
            print('https://t.me/onigamaforex/'+mid,flush=True)
if __name__=='__main__':
    os.umask(0o077)
    token=Path('/etc/ofx-onigama/token').read_text().strip()
    path=Path('/root/.ofx-guide-quiz-v3')
    path.mkdir(exist_ok=True)
    publish(path)
