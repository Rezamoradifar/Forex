"""Re-run the selected and original rules from three unmodified public H1 samples."""
from pathlib import Path
import argparse,json
import pandas as pd
from compare import load,features,simulate,screen
SAMPLES = [('k.csv','2019','2022-03-05'),('f.csv','2025-02-01','2026-05-16'),('g.csv','2026-06-01','2026-09-26')]
def evaluate(root, output):
    output.mkdir(parents=True,exist_ok=True)
    table=[]; ledger=[]
    for fname,begin,end in SAMPLES:
        data=load(root/fname)
        if fname=='k.csv':
            picks=screen(data[data.index<'2019'])
            if picks[0]['plan']!='momentum':
                raise ValueError('Selection changed. Recheck data before comparing.')
            (output/'selection.json').write_text(json.dumps(picks,indent=2)+'\n')
        feats=features(data)
        for key in ('cross','momentum'):
            for costs in ('base','stress'):
                stats,trades=simulate(data,feats,key,begin,end,costs)
                table.append(dict(sample=fname,**stats))
                ledger.extend(dict(sample=fname,plan=key,costs=costs,**t) for t in trades)
    pd.DataFrame(table).to_csv(output/'comparison.csv',index=False)
    pd.DataFrame(ledger).to_csv(output/'trade_log.csv',index=False)
    print(pd.DataFrame(table).to_string(index=False))
if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('data',type=Path)
    cli.add_argument('output',type=Path)
    args=cli.parse_args()
    evaluate(args.data,args.output)
