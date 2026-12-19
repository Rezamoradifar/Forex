"""No terminal or broker needed. Dependencies are listed in research/requirements.txt."""
from pathlib import Path
import sys,unittest,hashlib,json
import numpy as np
import pandas as pd
REPO=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'research'))
from compare import execution, size, features, simulate, load

def fixture(n=330):
    index=pd.date_range('2026-03-01',periods=n,freq='h')
    data=np.arange(n)*5+108000
    return pd.DataFrame(dict(open=data,high=data+20,low=data-20,close=data+8),index=index)

class MomentumTests(unittest.TestCase):
    def test_signal_uses_only_complete_history(self):
        x=fixture()
        x.iloc[250]=[109200,109330,109190,109327]
        atr,s=features(x)
        self.assertEqual(s['momentum'][251],1)
        x.iloc[251:]+=20000
        other,signals=features(x)
        np.testing.assert_array_equal(atr[:252],other[:252])
        for k in s:
            np.testing.assert_array_equal(s[k][:252],signals[k][:252])
    def test_gap_cannot_replay_signal(self):
        x=fixture()
        x.iloc[250]=[109200,109330,109190,109327]
        x=x.drop(x.index[251])
        self.assertEqual(features(x)[1]['momentum'][251],0)
    def test_stop_first_when_intrabar_path_unknown(self):
        self.assertEqual(execution(1,100,150,60,90,130,8,1),(89,'both_stop'))
        self.assertEqual(execution(-1,100,150,60,120,70,8,1),(121,'both_stop'))
    def test_gap_through_stop_charged_at_open(self):
        self.assertEqual(execution(1,60,95,58,90,120,8,1),(59,'gap_stop'))
    def test_short_pays_ask_spread(self):
        self.assertEqual(execution(-1,100,112,89,120,80,8,1),(121,'stop'))
    def test_size_skips_unaffordable_minimum(self):
        self.assertEqual(size(1000,191,110000),0)
        self.assertEqual(size(1000,190,110000),.01)
        self.assertEqual(size(1000,80,110000),.01)
    def test_daily_cap_and_latched_peak(self):
        x=fixture(1500)
        x['low']-=400
        fake=(np.full(len(x),70.),{'momentum':np.ones(len(x),dtype=int)})
        meta,trades=simulate(x,fake,'momentum','2026-03-01','2026-06-01','stress')
        self.assertTrue(meta['halt'])
        self.assertEqual(len(trades),len({r['time'][:10] for r in trades}))
        self.assertLess(trades[-1]['balance'],950)
    def test_release_integrity_and_offline_defaults(self):
        manifest=json.loads((REPO/'checksums.json').read_text())
        self.assertEqual(len(manifest['files']),10)
        for entry in manifest['files']:
            self.assertEqual(hashlib.sha256((REPO/entry['source']).read_bytes()).hexdigest(),entry['sha256'])
        cfg=(REPO/'config/ORO-EURUSD-Momentum.ini').read_text()
        self.assertIn('AllowLiveTrading=0',cfg)
        self.assertIn('UseRemote=0',cfg)
        self.assertIn('UseCloud=0',cfg)
        self.assertNotRegex(cfg.lower(),'password=|login=')
        preset=(REPO/'MQL5/Profiles/Tester/ORO-EURUSD-Momentum.set').read_text()
        self.assertIn('EnableDemoOrders=false',preset)
        self.assertIn('MaxEntriesPerDay=1',preset)
        code=(REPO/'MQL5/Experts/ForexMomentumDemo.mq5').read_text()
        self.assertIn('== ACCOUNT_TRADE_MODE_DEMO',code)
        self.assertIn('EnableDemoOrders = false',code)
        self.assertIn('if(!EnvironmentAllowed()',code)

if __name__=='__main__': unittest.main()
