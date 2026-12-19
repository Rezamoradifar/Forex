"""Cross-check the EA's numerical Direction function on closed historical bars.
Requires g++, numpy and pandas. Never connects to a broker.
"""
from pathlib import Path
import tempfile, subprocess, argparse
import numpy as np
from compare import features, load


def verify(folder):
    source=(Path(__file__).resolve().parents[1]/'MQL5/Experts/ForexMomentumDemo.mq5').read_text()
    rule=source[source.index('int Direction('):source.index('bool ClosedSignal(')]
    main="""
#include <iostream>
int main() {
    double f, s, a, op, hi, lo, cl, atr;
    int hour, day;
    while (std::cin>>f>>s>>a>>op>>hi>>lo>>cl>>atr>>hour>>day)
        std::cout << Direction(f,s,a,op,hi,lo,cl,atr,hour,day) << '\\n';
}
"""
    with tempfile.TemporaryDirectory() as work:
        binary=Path(work)/'signal'
        subprocess.run(['g++','-std=c++17','-Wall','-Werror','-x','c++','-','-o',str(binary)],
                       input=(rule+main).encode(), check=True)
        for f in ('k.csv','f.csv','g.csv'):
            frame=load(folder/f)
            atr,signals=features(frame)
            x=frame/100000.
            cols=[x.close.ewm(span=n,adjust=False).mean().shift() for n in (20,50,200)]
            cols += [x[k].shift() for k in ('open','high','low','close')]
            cols += [atr/100000.,x.index.hour,(x.index.dayofweek+1)%7]
            indices=np.flatnonzero((np.arange(len(x))>=220)&(x.index.to_series().diff().dt.total_seconds().to_numpy()==3600))
            rows=np.column_stack(cols)[indices]
            payload=''.join(' '.join(map(str,row[:8]))+' %d %d\n'%(row[8],row[9]) for row in rows)
            got=subprocess.run([str(binary)],input=payload.encode(),capture_output=True,check=True)
            actual=np.fromstring(got.stdout,dtype=int,sep=' ')
            np.testing.assert_array_equal(actual,signals['momentum'][indices])
            print(f,'bars',len(indices),'signal matches',np.count_nonzero(actual),'mismatches',0)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('folder',type=Path)
    verify(cli.parse_args().folder)
