"""XAUUSD M5 bid OHLC replay. Python 3.10+, no network, no orders.
Timestamps are broker wall clock encoded as epoch seconds, price units cents.
EMA and ATR signals are computed only at a completed M15/H1 close. No bar's
final price, range or spread is used in the decision at that same bar's open.
"""
import csv, hashlib, itertools, json, math, sys
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter
DIGEST='6dd24e33bb6bfe4124354b7009e88e5625b1bd50f73cd82183eb83c7af395c57'
COST={'base':(27,5,20,0),'stress':(45,20,20,0),'carry':(45,20,20,60)}
# name, signal, stop / ATR, target / stop
PLANS=[('v310','impulse',4,3),('wide','impulse',6,3),('run','impulse',4,4),
       ('break','breakout',4,3),('confirmed','impulse_break',4,3),
       ('aligned','h4',4,3),('long','long',4,3),('long_run','long',4,4),
       ('h1','hourly',4,3),('quality','liquid',4,3),('pullback','retest',4,3),
       ('body','body',4,3)]
def stamp(t):return datetime.fromtimestamp(t,timezone.utc)
def load(path):
    if hashlib.sha256(path.read_bytes()).hexdigest()!=DIGEST:raise ValueError('Snapshot mismatch')
    rows=[]
    with path.open() as f:
        rd=csv.reader(f)
        assert next(rd)==['time','open','high','low','close','spread','ticks']
        for t,o,h,l,c,s,n in rd:
            t=int(t)
            px=[int(round(float(x)*100)) for x in (o,h,l,c)]
            o,h,l,c=px
            assert t%300==0 and (not rows or t>rows[-1][0]) and 0<l<=min(o,c)<=max(o,c)<=h and int(s)>=0
            rows.append((t,o,h,l,c,int(s)))
    return rows
def aggregate(rows,period):
    prior=a=b=c=None
    trs=[];his=[];los=[]
    for tm,gg in itertools.groupby(rows,key=lambda x:x[0]//period):
        block=list(gg)
        t=(tm+1)*period
        op,hi,lo,cl=block[0][1],max(b[2] for b in block),min(b[3] for b in block),block[-1][4]
        if prior is None:prior=a=b=c=cl
        a+=(cl-a)*(2/21); b+=(cl-b)*(2/51); c+=(cl-c)*(2/201)
        trs.append(max(hi,prior)-min(lo,prior))
        if len(trs)>=221:
            trend=int(a>b>c)-int(a<b<c)
            atr=sum(trs[-14:])/14
            loc=(cl-lo)/(hi-lo) if hi>lo else .5
            impulse=int(trend==1 and cl-op>atr+1e-8 and loc>.85+1e-12)-int(trend==-1 and op-cl>atr+1e-8 and loc<.15-1e-12)
            breakout=int(trend==1 and cl>max(his[-20:]))-int(trend==-1 and cl<min(los[-20:]))
            retest=int(trend==1 and lo<=a<cl and loc>.75 and cl>op)-int(trend==-1 and hi>=a>cl and loc<.25 and cl<op)
            yield t,(trend,atr,impulse,breakout,retest,int(cl>op)-int(cl<op))
        prior=cl;his.append(hi);los.append(lo)
def build(rows):
    hourly=dict(aggregate(rows,3600)); h4=dict(aggregate(rows,14400))
    offers={n:{} for n,*_ in PLANS}
    for t,(side,atr,imp,brk,rt,_) in aggregate(rows,900):
        dt=stamp(t)
        if not (dt.weekday()<5 and 7<=dt.hour<=18 and not (dt.weekday()==4 and dt.hour>=14)):continue
        hour=t//3600*3600
        if not side or hour not in hourly or hourly[hour][0]!=side:continue
        tests=dict(impulse=imp,breakout=brk,impulse_break=imp and brk,h4=imp and h4.get(t//14400*14400,[0])[0]==side,
            long=imp>0,hourly=imp and hour==t,liquid=imp and atr>=200,retest=rt,body=imp and hourly[hour][5]==side)
        for name,signal,k,r in PLANS:
            if tests[signal]:offers[name][t]=(side,math.ceil(k*atr-1e-8),r)
    return offers
def risk(eq,high,day,old):
    frac=0 if eq<=.95*high else .0001 if eq<=.965*high else .0003 if eq<=.98*high else .0008
    return eq*frac if old else max(0,min(eq*frac,eq-.95*high,eq-.99*day))
def simulate(rows,sigs,cost,capital,old=False):
    floor,slip,fee,finance=COST[cost]
    eq=peak=bal=capital
    dd=0;halt=False
    pos=None;today=-1;entries=0;blocked=False
    month={};deals=[];flags=Counter()
    def mark(px):
        if not pos:return bal
        side,fill,sl,tp,v,opened=pos
        return bal+(side*(px+(spread if side<0 else 0)-fill)-fee)*v
    def track(value):
        nonlocal peak,dd,halt,blocked
        peak=max(peak,value)
        dd=max(dd,1-value/peak)
        if value<=.95*peak:halt=True
        if value<=.99*day:blocked=True
    for t,o,h,l,c,spread,valid,ym in rows:
        date=t//86400
        if date!=today:
            if pos and finance:bal-=finance*pos[4]*(date-today)
            day=mark(o);today=date;entries=0;blocked=False
        eq=mark(o);track(eq)
        if not pos and not blocked and not halt and entries<3 and t in sigs:
            side,dist,r=sigs[t]
            price=o+(spread if side>0 else 0)
            dist=max(dist,spread+1)
            budget=risk(eq,peak,day,old)
            volume=math.floor(min(50,budget/(dist+60))*100)/100
            if spread>50 or not valid:flags['filtered']+=1
            elif volume>=.01 and volume*(dist+60)<=budget and price*volume/500<=eq*.8:
                pos=(side,price+side*slip,price-side*dist,price+side*r*dist,volume,t)
                flags['orders']+=1;entries+=1
                flags['maxday']=max(flags['maxday'],entries)
        if pos:
            side,fill,sl,tp,v,opened=pos
            shift=spread if side<0 else 0
            adverse= (l if side>0 else h)+shift
            favorable= (h if side>0 else l)+shift
            px=None
            if side*(o+shift-sl)<=0:px=o+shift;flags['gap']+=1
            elif side*(o+shift-tp)>=0:px=tp
            elif side*(adverse-sl)<=0:
                px=sl
                if side*(favorable-tp)>=0:flags['both']+=1
            else:
                track(mark(adverse-shift))
                if side*(favorable-tp)>=0:px=tp
                else:track(mark(favorable-shift))
            if px is not None:
                gross=(side*(px-side*slip-fill)-fee)*v
                bal+=gross
                deals.append(gross-finance*v*(date-opened//86400))
                pos=None
        eq=mark(c);track(eq);month[ym]=eq
    assert len(deals)+int(bool(pos))==flags['orders'] and flags['maxday']<=3
    if not pos:assert abs(sum(deals)+capital-bal)<1e-4
    prev=capital;monthly={};yearly={}
    for k,value in month.items():
        monthly[k]=round(100*(value/prev-1),5);prev=value
        yearly[k[:4]]=value
    prev=capital
    for k,value in yearly.items():
        yearly[k]=round(100*(value/prev-1),5);prev=value
    return dict(net=round(100*(eq/capital-1),4),realized=round(100*(bal/capital-1),4),dd=round(100*dd,4),
        trades=len(deals),wins=sum(v>0 for v in deals),pf=round(sum(x for x in deals if x>0)/(-sum(x for x in deals if x<0)),3) if any(x<0 for x in deals) else None,
        open=int(bool(pos)),halt=halt,monthly=monthly,yearly=yearly,flags=dict(flags))
def prepare(rows,cost,start,end):
    floor=COST[cost][0]
    prev=last=0
    data=[]
    for t,o,h,l,c,sp in rows:
        if start<=t<end:
            # At the first quote after a gap, skip entries and widen exits.
            valid=t-prev==300
            spread=max(floor,last,0 if valid else 55)
            data.append((t,o,h,l,c,spread,valid,stamp(t).strftime('%Y-%m')))
        prev,last=t,sp
    return data
def rank(result):
    train=[result['train_'+s] for s in ('base','stress')]
    val=[result['val_'+s] for s in ('base','stress')]
    ok=all(not z['halt'] and z['net']>0 for z in train+val) and train[0]['trades']>=70 and val[0]['trades']>=25
    a,b=train[1],val[1]
    score=min(a['net']/3,b['net'])+.25*(a['net']/3+b['net'])-.4*max(a['dd'],b['dd'])
    return (ok,round(score,4))
def run(path,capital,test=False):
    data=load(path)
    epoch=lambda year:int(datetime(year,1,1,tzinfo=timezone.utc).timestamp())
    if not test:data=[r for r in data if r[0]<epoch(2026)]
    signals=build(data)
    plans={k:{} for k in signals}
    for split,start,end in [('train',2022,2025),('val',2025,2026)]:
        for cost in ('base','stress'):
            rows=prepare(data,cost,epoch(start),epoch(end))
            for n,results in plans.items():results[split+'_'+cost]=simulate(rows,signals[n],cost,capital,n=='v310')
    winner=max(plans,key=lambda k:rank(plans[k]))
    if not rank(plans[winner])[0]:raise ValueError('No eligible strategy')
    for k,res in sorted(plans.items(),key=lambda x:rank(x[1]),reverse=True):
        print(k,rank(res),[(z['net'],z['dd'],z['trades']) for z in res.values()])
    if not test:return
    finals={}
    for split,start,end in [('recent',2026,2027),('all',2022,2027)]:
        for cost in COST:
            rows=prepare(data,cost,epoch(start),epoch(end))
            for n in ('v310',winner):
                z=simulate(rows,signals[n],cost,capital,n=='v310')
                finals[n+'_'+split+'_'+cost]=z
                print(n,split,cost,{k:v for k,v in z.items() if k!='monthly'})
    return dict(frozen=winner,hash=DIGEST,n=len(data),first=str(stamp(data[0][0])),last=str(stamp(data[-1][0])),selection=plans,tests=finals)
if __name__=='__main__':
    report=run(Path(sys.argv[1]),float(sys.argv[2]),len(sys.argv)>3)
    if report:Path(sys.argv[3]).write_text(json.dumps(report,indent=2))
