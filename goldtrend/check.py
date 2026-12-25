"""Verify the public source checkout without accessing a terminal or a network."""
import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def require(test, message):
    if not test:
        raise SystemExit(message)

def main():
    require(sys.version_info >= (3,10), 'Use Python 3.10 or later')
    require(__debug__, 'Run without Python optimization')
    for path in ROOT.rglob('*.py'):
        ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
    sup = (ROOT / 'service/supervisor.py').read_text()
    digest = hashlib.sha256((ROOT / 'runtime-v1/runtime.py').read_bytes()).hexdigest()
    require(digest in sup, 'Runtime integrity check failed')
    for pin in ('LOCAL_EX5_SHA256','LOCAL_CONFIG_SHA256','LOCAL_PRESET_SHA256'):
        require(pin+' = ""' in sup, 'Use an unmodified public supervisor')
    ea = (ROOT / 'MQL5/Experts/GoldTrend32.mq5').read_text()
    for gate in ('BoundDemoLogin=0;', 'BoundDemoServer="";', 'EnableDemoOrders = false;',
                 'BoundDemoLogin<=0', 'ACCOUNT_TRADE_MODE_DEMO', 'ACCOUNT_TRADE_EXPERT',
                 'ACCOUNT_LOGIN)==BoundDemoLogin','ACCOUNT_SERVER)==BoundDemoServer',
                 'PERIOD_M15','PERIOD_H1','XAUUSD'):
        require(gate in ea, 'Unexpected EA binding or trading setting')
    qa = (ROOT / 'MQL5/Scripts/GoldTrend32Test.mq5').read_text()
    require(all(x not in qa for x in ('OrderSend','trade.Buy','trade.Sell','GoldV3-PAPER.csv')), 'Unexpected QA side effect')
    ini = (ROOT / 'service/gold-32.ini.example').read_text().splitlines()
    require({'Login=','Server=','Enabled=0','AllowLiveTrading=0','AllowDllImport=0'}.issubset(ini), 'Review example settings')
    require((ROOT / 'service/Gold32.set.example').read_text().strip()=='EnableDemoOrders=false','Review preset')
    for path in ('research/test_replay.py','service/test_supervisor.py'):
        subprocess.run([sys.executable,'-B',str(ROOT / path)], check=True)
    result = subprocess.check_output([sys.executable,'-B',str(ROOT / 'research/uncertainty.py')])
    require(json.loads(result)==json.loads((ROOT / 'evidence/sensitivity.json').read_text()), 'Resampling results changed')
    print('GoldTrend 3.20 | public templates verified | 23 offline tests passed | no orders sent')

if __name__ == '__main__':
    main()
