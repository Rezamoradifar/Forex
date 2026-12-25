"""Exploratory paired moving block bootstrap. Not a forecast, does not remove selection bias."""
from pathlib import Path
import math,json,random
def distribution(a,b,block=3,repeats=10000):
    assert set(a)==set(b) and len(a)%block==0
    keys=sorted(a);n=len(keys)
    rng=random.Random(262026)
    x=[];y=[];delta=[]
    for _ in range(repeats):
        dates=[keys[(start+i)%n] for start in [rng.randrange(n) for _ in range(n//block)] for i in range(block)]
        u,v=(100*(math.prod(1+data[d]/100 for d in dates)-1) for data in (a,b))
        x.append(u);y.append(v);delta.append(v-u)
    def span(z):
        z.sort()
        return [round(z[int(q*repeats)],4) for q in (.025,.5,.975)]
    return dict(block=block,replications=repeats,nmonths=n,old_pct=span(x),new_pct=span(y),difference_pp=span(delta))
def run():
    data=json.loads((Path(__file__).parent.parent/'evidence'/'replay.json').read_text())
    return {period:distribution(*[data[k+'_'+period]['monthly'] for k in ('v310','long_run')]) for period in ('all_base','all_stress','all_carry','recent_base')}
if __name__=='__main__':print(json.dumps(run(),indent=2))
