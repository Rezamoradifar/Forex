import os, json, sqlite3, io, unittest, tempfile, time, threading
from pathlib import Path
from unittest.mock import patch, Mock
from wsgiref.simple_server import make_server,WSGIRequestHandler
from datetime import datetime, timezone
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError
import server as s, ofx_bot as bot
class Quiet(WSGIRequestHandler):
    def log_message(self,*a):pass
class Service(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'contacts.db'
        self.cfg={'key':'K'*64,'password':'dummy','url':'https://example.org/ofx/','sender':'no-reply@example.org'}
        self.db=s.Store(self.path,self.cfg)
        self.messages=[]
        self.payload=dict(email='ExamPle@Example.org',lang='en',consent=True,source='website_button',actor='888')
    def tearDown(self):
        self.db.c.close()
        self.temp.cleanup()
    def request(self,action='subscribe',**kw):
        return self.db.request(action,{**self.payload,**kw},True,'')
    def code(self):
        self.assertTrue(self.db.work(lambda *msg:self.messages.append(msg)))
        return self.messages[-1][-2]
    def test_confirm(self):
        self.assertEqual(self.request(),202)
        self.assertEqual(self.db.stats()['active'],0)
        code=self.code()
        self.assertIsNone(self.db.confirm(code,'889'))
        self.assertEqual(self.db.confirm(code,'888'),'subscribe')
        self.assertIsNone(self.db.confirm(code,'888'))
        self.assertEqual(self.db.stats()['web'],1)
        self.request(source='telegram')
        self.db.confirm(self.code(),'888')
        self.assertEqual(self.db.stats()['web'],1)
        self.assertEqual(self.db.stats()['active'],1)
        self.request('unsubscribe')
        self.assertEqual(self.db.stats()['active'],1)
        self.db.confirm(self.code(),'888')
        self.assertEqual(self.db.stats()['active'],0)
        self.assertEqual(self.db.stats()['unsubscribed'],1)
        self.assertNotIn('example.org',' '.join(self.db.c.iterdump()))
    def test_limit(self):
        self.request()
        code=self.code()
        for _ in range(5):self.assertIsNone(self.db.confirm('00000000' if code!='00000000' else '00000001','888'))
        self.assertIsNone(self.db.confirm(code,'888'))
        self.assertEqual(self.db.stats()['pending'],0)
        for i in range(15):r=self.request(email='x%d@example.org'%i)
        self.assertEqual(r,429)
    def test_invalid(self):
        for addr in ('invalid','bad..mail@example.com','a@example.org\nBcc:a@b.cc','=bad@some.org'):
            self.assertEqual(self.request(email=addr),400)
        for val in (1,False,'true',None):self.assertEqual(self.request(consent=val),400)
        self.assertEqual(self.db.stats()['pending'],0)
    def test_expire(self):
        self.request()
        code=self.code()
        with patch.object(s,'now',return_value=int(time.time())+901):
            self.assertIsNone(self.db.confirm(code,'888'))
            self.assertEqual(self.db.stats()['pending'],0)
    def test_export(self):
        self.request()
        self.db.confirm(self.code(),'888')
        self.request(email='pending@example.org',actor='456')
        out=io.StringIO()
        s.export(self.path,out)
        self.assertIn('example@example.org,website_button',out.getvalue())
        self.assertNotIn('pending@example.org',out.getvalue())
    def test_worker(self):
        self.request()
        def bad(*args):raise ConnectionError()
        for _ in range(3):
            self.db.c.execute('UPDATE pending SET next=0')
            self.db.work(bad)
        self.assertEqual(self.db.stats()['failed'],1)
        self.assertEqual(self.db.stats()['active'],0)
    def test_email(self):
        client=Mock()
        with patch.object(s,'smtp',return_value=client):
            s.send(self.cfg,'test@example.org','fa','subscribe','12344321',True)
            msg=client.send_message.call_args.args[0]
            self.assertIn('/confirm 12344321',msg.get_content())
            self.assertEqual(msg['To'],'test@example.org')
    def test_flow(self):
        app=s.make_app(self.db)
        with make_server('127.0.0.1',0,app,handler_class=Quiet) as http:
            thread=threading.Thread(target=http.serve_forever,daemon=True)
            thread.start()
            try:
                def web(path,data=None,origin='https://example.org',typ='application/json'):
                    req=Request('http://127.0.0.1:'+str(http.server_port)+path,data,{'Origin':origin,'Content-Type':typ})
                    try:
                        with build_opener(ProxyHandler({})).open(req) as r:return r.status,r.read()
                    except HTTPError as err:return err.code,b''
                self.assertEqual(web('/internal/stats',b'{}')[0],404)
                self.assertEqual(web('/ofx/')[0],200)
                self.assertEqual(web('/ofx/api/subscribe',b'{}','https://invalid.example.com')[0],403)
                self.assertEqual(web('/ofx/api/subscribe',json.dumps(self.payload).encode())[0],202)
                url='/ofx/verify/'+self.code()
                self.assertEqual(web(url)[0],200)
                self.assertEqual(self.db.stats()['active'],0)
                self.assertEqual(web(url,b'accept=yes',typ='application/x-www-form-urlencoded')[0],200)
                self.assertEqual(self.db.stats()['web'],1)
                self.assertEqual(web(url)[0],410)
                self.assertEqual(web('/ofx/unsubscribe',b'email=example%40example.org',typ='application/x-www-form-urlencoded')[0],202)
                url='/ofx/verify/'+self.code()
                self.assertEqual(web(url,b'accept=yes',typ='application/x-www-form-urlencoded')[0],200)
                self.assertEqual(self.db.stats()['active'],0)
                out=[]
                def chat(cmd):
                    t=datetime.now(timezone.utc)
                    return bot.handle({'text':cmd,'date':int(t.timestamp()),'chat':{'id':888,'type':'private'},'from':{'id':888,'is_bot':False}},t,888,lambda method,**opts:out.append(opts))
                with patch.dict(os.environ,OFX_LEADS_KEY=self.cfg['key']),patch.object(bot,'HTTPConnection',lambda host,port,timeout:saved(host,http.server_port,timeout=timeout)):
                    saved=__import__('http.client',fromlist=['HTTPConnection']).HTTPConnection
                    for message in ('/start sitebrief_fa','/subscribe','test2@example.org'):self.assertTrue(chat(message))
                    self.assertTrue(chat('/confirm '+self.code()))
                    self.assertEqual(self.db.stats()['web'],1)
                    self.assertTrue(chat('/leads'))
                    self.assertNotIn('example.org',out[-1]['text'])
                    self.assertTrue(chat('/unsubscribe test2@example.org'))
                    self.assertTrue(chat('/confirm '+self.code()))
                    self.assertEqual(self.db.stats()['active'],0)
            finally:http.shutdown()
if __name__=='__main__':unittest.main()
