"""Reproducible, next-open, EURUSD H1 strategy screening. No trading API."""
import argparse, json, math
from pathlib import Path
import numpy as np
import pandas as pd

# Stop in ATR units, target in multiples of the stop. Exact same sizing reserve for all.
PLANS = dict(cross=(2,2), trend_break=(2,3), squeeze=(1.75,3), pullback=(1.8,2),
             fade=(2,1.5), false_break=(1.7,2), session_break=(1.8,2.5), momentum=(2,3),
             retest=(1.7,2.5), reversal=(2,2), range_fade=(2,1.5), quiet_break=(2,3))
# Spread and adverse slippage per fill, in 0.00001 points. USD per round lot and per night.
COSTS = {'base':(8,1,7,5), 'stress':(16,3,20,10)}
START = 1000.
REQUIRED = ['open','high','low','close']

def load(path):
    frame=pd.read_csv(path)
    ts=pd.DatetimeIndex(pd.to_datetime(frame.iloc[:,0], errors='raise')).tz_localize(None)
    if ts.hasnans or not ts.is_monotonic_increasing or not ts.is_unique or (ts!=ts.floor('h')).any():
        raise ValueError('Hourly times must be sorted, unique and on the hour')
    x=frame[REQUIRED].astype(float)
    if x.close.median()<10:
        x=x*100000
    if not np.isfinite(x).all().all() or x.min().min()<50000 or x.max().max()>200000:
        raise ValueError('Check EURUSD units and missing values')
    if (x.high<x[['open','close']].max(axis=1)).any() or (x.low>x[['open','close']].min(axis=1)).any():
        raise ValueError('Invalid OHLC')
    x=x.round().astype('int64')
    x.index=ts
    return x

def features(x):
    h,l,c,o=x.high,x.low,x.close,x.open
    tr=pd.concat((h-l,(h-c.shift()).abs(),(l-c.shift()).abs()),axis=1).max(axis=1)
    atr=tr.rolling(14).mean()
    fast,slow,anchor=[c.ewm(span=n,adjust=False).mean() for n in (20,50,200)]
    up=(fast>slow)&(slow>anchor)
    down=(fast<slow)&(slow<anchor)
    hh=lambda n: h.shift().rolling(n).max()
    ll=lambda n: l.shift().rolling(n).min()
    ma=c.rolling(20).mean()
    z=(c-ma)/c.rolling(20).std(ddof=0).replace(0,np.nan)
    tight=(fast-slow).abs()<atr
    quiet=atr.shift()<tr.shift().rolling(96).mean()
    body=c-o
    mode=(c-l)/(h-l).replace(0,np.nan)
    # Index i denotes the executable bar. All price features use i-1 at the latest.
    hour=x.index.hour.to_numpy()
    day=x.index.dayofweek.to_numpy()
    valid=(x.index.to_series().diff()==pd.Timedelta(hours=1)).to_numpy()
    signals={}
    def add(key,long,short,first=7,last=18):
        sig=(long.astype(int)-short.astype(int)).shift(fill_value=0).to_numpy()
        if key!='cross':
            sig[~valid | (day>4) | ((day==4)&(hour>=14)) | (hour<first) | (hour>last)]=0
        signals[key]=sig
    add('cross',(fast>slow)&(fast.shift()<=slow.shift()),(fast<slow)&(fast.shift()>=slow.shift()))
    add('trend_break',up&(c>hh(48)),down&(c<ll(48)))
    add('squeeze',quiet&(c>hh(20))&(c>anchor),quiet&(c<ll(20))&(c<anchor))
    add('pullback',up&(l<=fast)&(c>fast)&(mode>.75),down&(h>=fast)&(c<fast)&(mode<.25))
    add('fade',(z.shift()<-2)&(z>=-2),(z.shift()>2)&(z<=2))
    add('false_break',(l<ll(24))&(c>ll(24))&(mode>.65),(h>hh(24))&(c<hh(24))&(mode<.35))
    add('session_break',c>hh(8),c<ll(8),8,11)
    add('momentum',up&(body>atr)&(mode>.85),down&(body<-atr)&(mode<.15))
    add('retest',up&(l<slow)&(c>slow)&(body>0),down&(h>slow)&(c<slow)&(body<0))
    add('reversal',(z<-2)&(c>anchor)&(mode>.35),(z>2)&(c<anchor)&(mode<.65))
    add('range_fade',tight&(z<-2),tight&(z>2),13,20)
    add('quiet_break',quiet&(c>hh(12))&(body>0),quiet&(c<ll(12))&(body<0),7,11)
    return atr.shift().to_numpy(),signals

def execution(side, opening, high, low, stop, target, spread, slip):
    # Quote OHLC is treated as bid. Shorts liquidate at ask. Stop first if ambiguous.
    delta=spread if side<0 else 0
    op,hi,lo=opening+delta,high+delta,low+delta
    if side*(op-stop)<=0: return op-side*slip,'gap_stop'
    if side*(op-target)>=0: return target-side*slip,'gap_target'
    stop_hit=lo<=stop if side>0 else hi>=stop
    take_hit=hi>=target if side>0 else lo<=target
    if stop_hit: return stop-side*slip, 'both_stop' if take_hit else 'stop'
    if take_hit: return target-side*slip,'target'
    return None,''

def size(equity,dist,price):
    # 1.00 lot EURUSD, USD account: $1/point. Reserve 20 points each side and $20/lot.
    lot=math.floor(equity*.0025/(dist+60)*100)/100
    if lot<.01 or lot*(dist+60)>equity*.0025 or lot*price/500>equity*.8:
        return 0.
    return lot

def simulate(x, feats, key, start, end, costs='base', initial=START):
    factor,rr=PLANS[key]
    atr,signals=feats
    signal=signals[key]
    spread,slip,commission,overnight=COSTS[costs]
    times=x.index
    a=max(times.searchsorted(pd.Timestamp(start)),220)
    b=times.searchsorted(pd.Timestamp(end))
    if a>=b: raise ValueError('No bars after warm-up')
    arr=x.to_numpy().tolist()
    dates=times.date
    equity=peak=reference=float(initial)
    dd=0.
    daily=halt=False
    halted_at=''
    trades=[]
    position=None
    attempts=skips=0
    for i in range(a,b):
        op,hi,lo,cl=arr[i]
        if position:
            side,entry,stop,target,lot,index=position
            op_pnl=side*(op+(spread if side<0 else 0)-entry)
            fees=commission+(dates[i]-dates[index]).days*overnight
            value=equity+lot*(op_pnl-fees)
        else:
            value=equity
        if i==a or dates[i]!=dates[i-1]:
            reference=value
            daily=False
            attempts=0
        peak=max(peak,value)
        dd=max(dd,1-value/peak)
        daily |= value<=reference*.99
        if value<=peak*.95 and not halt:
            halt=True
            halted_at=str(times[i])
        if not position and not halt and not daily and attempts<(4 if key=='cross' else 1) and signal[i] and i>a:
            side=int(signal[i])
            quote=op+(spread if side>0 else 0)
            dist=max(math.ceil(atr[i]*factor-1e-8),spread+1)
            lot=size(equity,dist,quote)
            if lot:
                entry=quote+side*slip
                stop=quote-side*dist
                target=quote+side*math.ceil(rr*dist-1e-8)
                index=i
                position=(side,entry,stop,target,lot,index)
                attempts+=1
                fees=commission
            else:
                skips+=1
        if not position: continue
        price,reason=execution(side,op,hi,lo,stop,target,spread,slip)
        if price is None and i==b-1:
            price=cl+(spread if side<0 else 0)-side*slip
            reason='sample_end'
        if price is not None:
            pnl=lot*(side*(price-entry)-fees)
            equity+=pnl
            value=equity
            trades.append(dict(time=str(times[index]),out=str(times[i]),side=side,entry=entry,exit=price,
                               stop=stop,target=target,lot=lot,net=round(pnl,4),balance=round(equity,4),reason=reason))
            position=None
        else:
            value=equity+lot*(side*(cl+(spread if side<0 else 0)-entry)-fees)
        peak=max(peak,value)
        dd=max(dd,1-value/peak)
        daily |= value<=reference*.99
        if value<=peak*.95 and not halt:
            halt=True
            halted_at=str(times[i])
    pnl=[t['net'] for t in trades]
    losses=-sum(v for v in pnl if v<0)
    stats=dict(plan=key,costs=costs,bars=b-a,start=str(times[a]),end=str(times[b-1]),initial=initial,trades=len(trades),
        net_usd=round(equity-initial,2),pct=round(100*(equity/initial-1),3),dd_pct=round(dd*100,3),
        win_pct=round(100*sum(v>0 for v in pnl)/max(1,len(pnl)),2),
        profit_factor=round(sum(v for v in pnl if v>0)/losses,3) if losses else None,
        ambiguous=sum(t['reason']=='both_stop' for t in trades),skips=skips,halt=halted_at)
    return stats,trades

def screen(x):
    feats=features(x)
    results=[]
    for plan in PLANS:
        base,_=simulate(x,feats,plan,'2013','2019')
        stress,_=simulate(x,feats,plan,'2013','2019','stress')
        years=[simulate(x,feats,plan,str(y),str(y+1))[0]['pct'] for y in range(2013,2019)]
        # Penalize drawdown, stress losses and sparse sampling. Each annual slice starts flat.
        score=base['pct']-.6*base['dd_pct']+.25*min(0,stress['pct'])+.4*sum(n>0 for n in years)-max(0,50-base['trades'])*.05
        results.append(dict(plan=plan,score=round(score,4),net_pct=base['pct'],dd_pct=base['dd_pct'],trades=base['trades'],
                            stress_pct=stress['pct'],years=years,halt=base['halt']))
    return sorted(results,key=lambda r:-r['score'])

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('csv',type=Path)
    cli.add_argument('--screen',action='store_true')
    cli.add_argument('--start',default='2019')
    cli.add_argument('--end',default='2022-03-05')
    cli.add_argument('--plan',choices=PLANS,default='cross')
    cli.add_argument('--stress',action='store_true')
    cli.add_argument('--trades',type=Path)
    args=cli.parse_args()
    x=load(args.csv)
    if args.screen:
        print(json.dumps(screen(x[x.index<'2019']),indent=2))
    else:
        metrics,rows=simulate(x,features(x),args.plan,args.start,args.end,'stress' if args.stress else 'base')
        print(json.dumps(metrics,indent=2))
        if args.trades:
            pd.DataFrame(rows).to_csv(args.trades,index=False)
