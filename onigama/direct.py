"""OFX direct publishing. Check by default, post only on explicit request."""
import argparse, fcntl, hashlib, json, os, sys, urllib.request, urllib.error
from pathlib import Path
from urllib.parse import urlencode

lesson="""📊 OFX • Which market moved more?

Two hypothetical prices start at different levels. Gold rises from 2,500 to 2,525. Silver rises from 30 to 30.60. Which gained more in percentage terms?

<tg-spoiler>Silver gained 2%. Gold gained 1%. Divide each gain by its starting price before comparing the two.</tg-spoiler>

When reading the seven-market board, compare changes over the same time window. A larger price jump can still be a smaller percentage move.

#OnigamaFX #ChartQuiz"""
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
def publish(path, mode):
    bot=api('getMe')
    chat=api('getChat',chat_id='@onigamaforex')
    if bot.get('username','').lower()!='onigama_bot' or chat.get('username','').lower()!='onigamaforex' or chat.get('type')!='channel':sys.exit('Wrong destination or bot')
    member=api('getChatMember',chat_id=chat['id'],user_id=bot['id'])
    if member.get('can_post_messages') is not True:sys.exit('Missing post permission')
    print('Verified @onigamaforex')
    if mode=='check':
        print('Posting permission verified. No message sent.')
        return
    if mode=='text':
        print('Enter plain text, then press Enter:',flush=True)
        body=input().strip()
        if not body or len(body.encode('utf-16-le'))>8000:sys.exit('Invalid message length')
        options={}
    else:
        body=lesson
        options={'parse_mode':'HTML'}
    path.mkdir(mode=0o700,exist_ok=True)
    record=path/hashlib.sha256(body.encode()).hexdigest()
    with (path/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if not record.exists():
            with record.open('x') as out:
                out.write('pending');out.flush();os.fsync(out.fileno())
            msg=api('sendMessage',chat_id=chat['id'],text=body,disable_notification='true',**options)
            if msg['chat']['id']!=chat['id'] or not msg.get('message_id'):sys.exit('Check delivery')
            tmp=path/'result'
            tmp.write_text(str(msg['message_id']))
            tmp.replace(record)
            print('Published')
        else:print('Already attempted. No repeat sent.')
        mid=record.read_text()
        if not mid.isdigit():sys.exit('Unconfirmed. Check Telegram before any further action.')
        print('https://t.me/onigamaforex/'+mid)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['check','quiz','text'],default='check',nargs='?')
    args=p.parse_args()
    os.umask(0o077)
    token=Path('/etc/ofx-onigama/token').read_text().strip()
    if not token:sys.exit('Missing OFX token')
    publish(Path('/root/.ofx-direct-v1'),args.mode)
