"""Frozen candidates only, no tuning. Replay the subsequently observed days from flat."""
import json,sys,hashlib
from pathlib import Path
from datetime import datetime,timezone
import replay as m
AFTER='15ea6e456914d0c38a63f79ea9abc310c6cd45c95635f5105a17caf0db0c42bb'
def compare(history,extra,capital):
    raw=m.load(history)
    digest=m.DIGEST
    try:
        m.DIGEST=AFTER
        later=m.load(extra)
    finally:m.DIGEST=digest
    assert raw[-1][0]<later[0][0]
    start=int(datetime(2026,12,19,tzinfo=timezone.utc).timestamp())
    end=int(datetime(2026,12,25,tzinfo=timezone.utc).timestamp())
    dates=sorted(set(str(m.stamp(r[0]).date()) for r in later if r[0]>=start))
    rows=raw[-24000:]+later
    sig=m.build(rows)
    out={'dates':dates,'sha':AFTER,'total_extension_rows':len(later)}
    for cost in m.COST:
        r=m.prepare(rows,cost,start,end)
        for k in ('v310','long_run'):
            out[k+'_'+cost]=m.simulate(r,sig[k],cost,capital,k=='v310')
    return out
if __name__=='__main__':print(json.dumps(compare(Path(sys.argv[1]),Path(sys.argv[2]),float(sys.argv[3]))))
