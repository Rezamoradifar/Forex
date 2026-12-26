"""OFX bot interaction tests. No network or persistent data."""
from unittest.mock import patch
import unittest, os
import datetime as dt
import ofx_bot as b

class Flow(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime.now(dt.timezone.utc)
        self.bot_owner=75321
        self.results=[]
        self.patcher=patch.object(b,'_post',return_value=(202,{}))
        self.post=self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.env=patch.dict(os.environ,OFX_LEADS_URL='https://ofx.example.org/brief/')
        self.env.start()
        self.addCleanup(self.env.stop)
        b._prompts.clear()
    def send(self,text,uid=3456,lang='en',**kw):
        msg={'from':{'id':uid,'is_bot':False,'language_code':lang},'chat':{'id':uid,'type':'private'},
             'date':int(self.now.timestamp()),'text':text}
        msg.update(kw)
        def api(method,**data):
            self.assertEqual('sendMessage',method)
            self.assertEqual(uid,data['chat_id'])
            self.assertTrue(data['protect_content'])
            self.assertNotIn('recipient@example.org',data['text'])
            self.results.append(data)
        return b.handle(msg,self.now,self.bot_owner,api)
    def test_explicit(self):
        self.assertTrue(self.send('/start brief'))
        self.assertIn('up to 3 per week',self.results[-1]['text'])
        self.assertEqual('https://ofx.example.org/brief/privacy',self.results[-1]['reply_markup']['inline_keyboard'][0][1]['url'])
        self.assertFalse(self.send('recipient@example.org'))
        self.post.assert_not_called()
        self.assertTrue(self.send('/subscribe@Onigama_bot'))
        self.assertFalse(self.send('recipient@example.org',uid=164))
        self.post.assert_not_called()
        self.assertTrue(self.send('recipient@example.org'))
        self.post.assert_called_once_with('subscribe',{'email':'recipient@example.org','consent':True,'lang':'en','actor':'3456','source':'telegram'})
        self.assertFalse(self.send('recipient@example.org'))
    def test_privacy(self):
        self.assertTrue(self.send('/privacy'))
        self.assertTrue(self.send('/subscribe recipient@example.org'))
        self.post.assert_not_called()
        self.assertTrue(self.send('/cancelbrief'))
        self.assertFalse(self.send('recipient@example.org'))
        self.post.assert_not_called()
    def test_fa(self):
        self.send('/brief_fa')
        self.assertIn('۳ ایمیل',self.results[-1]['text'])
        self.send('/subscribe recipient@example.org')
        self.post.assert_called_once_with('subscribe',{'email':'recipient@example.org','lang':'fa','consent':True,'actor':'3456','source':'telegram'})
        self.send('/unsubscribe',lang='fa')
        self.send('recipient@example.org',lang='fa')
        self.post.assert_called_with('unsubscribe',{'lang':'fa','email':'recipient@example.org','actor':'3456','source':'telegram'})
        self.assertIn('لغو',self.results[-1]['text'])
    def test_boundaries(self):
        for x in ('/start','/start hub','/start sponsor','/offer hello','/offers','/oro','/ibstats','/off','/on','/canceloffer','/radar','/subscribe@otherbot','/start briefmore'):
            self.assertFalse(self.send(x))
        self.assertFalse(self.send('/brief',chat={'id':3456,'type':'group'}))
        self.assertFalse(self.send('/brief',forward_date=123))
        self.assertFalse(self.send('/brief',via_bot={'id':999}))
        self.assertFalse(self.send('/brief',date=0))
        self.assertFalse(self.send('/brief',uid=2,chat={'id':3,'type':'private'}))
        self.assertFalse(self.results)
        self.post.assert_not_called()
    def test_site(self):
        for url in ('', 'http://example.org/', 'https://user:pw@example.org/'):
            with patch.dict(os.environ,OFX_LEADS_URL=url):
                self.send('/start sitebrief')
                self.assertNotIn('reply_markup',self.results[-1])
                self.send('/privacy')
                self.assertNotIn('reply_markup',self.results[-1])
        self.send('/start sitebrief_fa')
        self.assertIn('۳ ایمیل',self.results[-1]['text'])
        self.send('/subscribe')
        self.send('recipient@example.org')
        self.post.assert_called_with('subscribe',{'email':'recipient@example.org','lang':'fa','consent':True,'actor':'3456','source':'website_button'})
        self.assertIn('/confirm 12345678',self.results[-1]['text'])
        self.send('/unsubscribe recipient@example.org')
        self.post.assert_called_with('unsubscribe',{'lang':'fa','email':'recipient@example.org','actor':'3456','source':'website_button'})
        self.post.return_value=(200,{})
        self.send('/confirm ۰۰۱۲۳۴۵۶')
        self.post.assert_called_with('confirm',{'actor':'3456','code':'00123456'})
        self.assertIn('تأیید شد',self.results[-1]['text'])
        self.assertNotIn('00123456',self.results[-1]['text'])
    def test_confirm(self):
        self.send('/confirm short')
        self.send('/confirm 123456789')
        self.assertFalse(self.send('/confirm 01234567',forward_date=12))
        self.assertFalse(self.send('/confirm 01234567',chat={'type':'channel','id':3456}))
        self.post.assert_not_called()
        for status,txt in ((400,'expired'),(429,'Too many'),(503,'unavailable'),(200,'confirmed')):
            self.post.return_value=(status,{})
            self.send('/confirm 01234567')
            self.post.assert_called_with('confirm',{'actor':'3456','code':'01234567'})
            self.assertIn(txt,self.results[-1]['text'])
            self.assertNotIn('01234567',self.results[-1]['text'])
    def test_stats(self):
        self.assertTrue(self.send('/leads'))
        self.assertFalse(self.results)
        self.post.assert_not_called()
        self.post.return_value=(200,dict(active=4,pending=2,unsubscribed=0,web=2,telegram=2,failed=1,mail_ready=True))
        self.send('/leads',self.bot_owner)
        self.assertIn('Confirmed  4',self.results[-1]['text'])
        self.post.assert_called_once_with('stats',{})
    def test_timeout(self):
        with patch.object(b.time,'monotonic',return_value=10):
            self.send('/subscribe')
        with patch.object(b.time,'monotonic',return_value=311):
            self.assertFalse(self.send('recipient@example.org'))
        self.post.assert_not_called()
    def test_failures(self):
        for status,txt in ((400,'format'),(429,'Too many'),(503,'unavailable')):
            self.post.return_value=(status,{})
            self.send('/subscribe')
            self.send('recipient@example.org')
            self.assertIn(txt,self.results[-1]['text'])
if __name__=='__main__':unittest.main()
