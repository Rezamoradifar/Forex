"""Offline gate tests. Load only pure functions, never run the service."""
import ast, unittest
from pathlib import Path
code=ast.parse(Path(__file__).with_name('supervisor.py').read_text())
code.body=[f for f in code.body if isinstance(f,ast.FunctionDef) and f.name in ['advance','classification','wanted']]
ns={'now':lambda:500}
exec(compile(code,'<supervisor>','exec'),ns)
class Flag:
    def __init__(self,val=False):self.val=val
    def exists(self):return self.val
    def is_file(self):return self.val
    def __truediv__(self,path):return self
class Tests(unittest.TestCase):
    def setUp(self):
        self.base=dict(connected=1,match=1,demo=1,account=1,expert=1,terminal=1,mql=1,input=1,initialized=1,fault=0,
            risk=1,daily=0,peak=0,armed=0,bars=300,attempts=0,positions=0,pending=0,sync=1,gold=1,contract=1,market=1,
            spread=27,active32=1,riskbp=8,simok=1,simopen=0,cap=3,simtoday=0,used=0,h1=1,fresh=1,utc=500)
    def test_base(self):
        self.assertEqual(ns['classification'](self.base),'READY')
        self.assertEqual(ns['classification'](dict(self.base,expert=0)),'BROKER_EA_DISABLED')
    def test_fail_closed(self):
        for k,v in dict(connected=0,match=0,demo=0,account=0,expert=0,terminal=0,mql=0,input=0,initialized=0,fault=1,
              risk=0,daily=1,peak=1,bars=100,attempts=1,positions=1,pending=1,sync=0,gold=0,contract=0,market=0,
              spread=51,active32=0,riskbp=9,simok=0,simopen=1,cap=4,simtoday=1,used=1,h1=0,fresh=0,utc=489).items():
            with self.subTest(k=k):
                d=dict(self.base,**{k:v})
                self.assertEqual(ns['advance'](495,d,ns['classification'](d),500)[2],0)
    def test_cap(self):
        self.assertEqual(ns['classification'](dict(self.base,simtoday=2,attempts=1,used=3)),'DAILY_ATTEMPT_USED')
        self.assertEqual(ns['classification'](dict(self.base,simtoday=1,attempts=1,used=1)),'SAFETY_HOLD')
    def test_expiry(self):
        advance=ns['advance']
        self.assertEqual(advance(0,self.base,'READY',500),(500,'CONFIRMING',0))
        self.assertEqual(advance(495,self.base,'READY',502)[2],515)
        self.assertIsNone(advance(500,self.base,'READY',503)[2])
        for h,t in [(505,500),(495,499),(495,511)]:
            self.assertEqual(advance(h,self.base,'READY',t)[2],0)
    def test_manual(self):
        ns.update(enable=Flag(True),stop=Flag(),halt=Flag(),files=Flag())
        self.assertTrue(ns['wanted']())
        for name in ('enable','stop','halt','files'):
            ns[name].val=not ns[name].val
            self.assertFalse(ns['wanted']())
            ns[name].val=not ns[name].val
if __name__=='__main__':unittest.main()
