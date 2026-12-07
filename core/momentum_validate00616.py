"""Offline validation. Signal ranks at completed cutoff; next-minute execution with costs.
Event study, not portfolio simulation. Input point-in-time membership + raw 1m bars.
"""
import argparse, json, math
from pathlib import Path
import pandas as pd
import numpy as np
from momentum00616 import utc,context,frame,measure,rankings,STEP,RULE,exact

def load_bars(path):
    d=pd.read_csv(path,dtype={'symbol':str,'timestamp':str});required={'symbol','timestamp','open','high','low','close','volume'}
    if not required.issubset(d):raise ValueError('Required columns: '+','.join(sorted(required)))
    return {s:frame(g[['timestamp','open','high','low','close','volume']].values.tolist()) for s,g in d.groupby('symbol',sort=False)}

def outcomes(f,observed,session_close,cost_bps=30):
    # Strict next full minute, not an already-open bar. Entry and exit at raw opens.
    entry=utc(observed).floor('min')+STEP;out={}
    for h in (5,15,30):
        end=entry+h*STEP
        if end>=session_close:out[f'net{h}']=None;continue
        try:
            z=exact(f,entry,end+STEP);a=float(z.Open.iloc[0]);b=float(z.Open.iloc[-1]);side=cost_bps/20000
            out[f'net{h}']=100*(b*(1-side)/(a*(1+side))-1)
        except (ValueError,KeyError):out[f'net{h}']=None
    return str(entry),out

def summarize(events):
    d=pd.DataFrame(events);out=[]
    if d.empty:return out
    for (strategy,period),g in d.groupby(['strategy','period']):
        for h in (5,15,30):
            a=g.dropna(subset=[f'net{h}']);v=a[f'net{h}'];days=a.groupby('day')[f'net{h}'].mean();n=len(days);ci=None
            if n>=20:
                # Resample complete day blocks, avoids treating same-day correlated names as independent.
                rng=np.random.default_rng(616);arr=days.to_numpy();sample=rng.choice(arr,(2000,n),replace=True).mean(axis=1);ci=[float(x) for x in np.quantile(sample,[.025,.975])]
            out.append(dict(strategy=strategy,period=period,horizon=h,events=len(g),evaluated=len(v),missing=len(g)-len(v),days=n,mean_net_pct=float(v.mean()) if len(v) else None,median_net_pct=float(v.median()) if len(v) else None,win_rate=float((v>0).mean()) if len(v) else None,day_mean_net_pct=float(days.mean()) if n else None,day_bootstrap_95=ci))
    return out

def replay(fs,membership,start,end,step=5,cost_bps=30,coverage_min=.9):
    # Day-specific historical membership; today's S&P list is NOT a valid historical substitute.
    import exchange_calendars as xc
    cal=xc.get_calendar('XNYS');days=cal.sessions_in_range(start,end);events=[];diagnostics=[];split=int(len(days)*.7)
    for di,d in enumerate(days):
        day=str(d.date());syms=list(dict.fromkeys(membership.get(day,[])));op,cl=cal.session_open(d),cal.session_close(d);period='development' if di<split else 'holdout'
        seen=set();attempts={0:0,15:0};passed={0:0,15:0}
        for observed in pd.date_range(op+pd.Timedelta(minutes=46,seconds=5),cl-pd.Timedelta(minutes=32),freq=f'{step}min'):
            for lag in (0,15):
                attempts[lag]+=1;c=context(observed,lag);rows=[];valid=0
                for s in syms:
                    try:
                        z=measure(fs[s],c);valid+=1
                        if z:rows.append(dict(z,symbol=s))
                    except (KeyError,ValueError):pass
                if not syms or valid/len(syms)<coverage_min:continue
                passed[lag]+=1;top,early=rankings(rows)
                for group,rr in [('momentum',top),('early',early),('momentum_no_chase',[r for r in top if not r['risk'].startswith('EXTENDED')])]:
                    for r in rr:
                        s=r['symbol'];strategy=f'{group}_{lag}m_lag';key=(strategy,s)
                        if key in seen:continue # first occurrence per symbol per session/strategy
                        seen.add(key);entry,out=outcomes(fs[s],observed,cl,cost_bps);events.append(dict(day=day,period=period,strategy=strategy,symbol=s,cutoff=str(c['cutoff']),observed=str(observed),entry=entry,**out))
        diagnostics.append(dict(day=day,members=len(syms),attempt0=attempts[0],pass0=passed[0],attempt15=attempts[15],pass15=passed[15]))
    return events,diagnostics

def forward(fs,log,cost_bps):
    events=[];seen=set();valid_days=set();sources=set();lines=Path(log).read_text(encoding='utf-8').splitlines()
    for line in lines:
        r=json.loads(line);observed=utc(r['observed']);cut=utc(r['cutoff']);c=context(observed)
        if r['rule']!=RULE or r['day']!=c['day'] or not 0<=(observed-cut).total_seconds()<=120 or r['valid']/r['total']<.9 or r['source'] not in ('WEBULL','ALPACA SIP'):raise ValueError('Invalid/mixed forward record')
        day=r['day'];valid_days.add(day);sources.add(r['source'])
        for group,key in [('momentum','rows'),('early','early_rows')]:
            for x in r[key]:
                s=x['symbol'];strategy=r['source']+'_'+group;dedup=(day,strategy,s)
                if dedup in seen:continue
                seen.add(dedup);entry,out=outcomes(fs[s],observed,c['close'],cost_bps) if s in fs else (None,dict(net5=None,net15=None,net30=None));events.append(dict(day=day,period='forward',strategy=strategy,symbol=s,cutoff=str(cut),observed=str(observed),entry=entry,**out))
    return events,dict(observed_days=len(valid_days),sources=sorted(sources),min_sessions_target=60,note='Observed sessions are not automatically qualified sessions; review coverage and missing outcomes.')

def main():
    p=argparse.ArgumentParser();p.add_argument('--bars',required=True);p.add_argument('--membership');p.add_argument('--start');p.add_argument('--end');p.add_argument('--forward-log');p.add_argument('--step',type=int,default=5);p.add_argument('--cost-bps',type=float,default=30);p.add_argument('--output',required=True);a=p.parse_args()
    if a.step<1 or not 0<=a.cost_bps<=1000:p.error('Invalid step/cost')
    fs=load_bars(a.bars)
    if a.forward_log:events,diag=forward(fs,a.forward_log,a.cost_bps)
    else:
        if not all([a.membership,a.start,a.end]):p.error('Need point-in-time membership, start and end')
        m=pd.read_csv(a.membership,dtype=str);membership=m.groupby('date').symbol.apply(list).to_dict();events,diag=replay(fs,membership,a.start,a.end,a.step,a.cost_bps)
    path=Path(a.output);path.mkdir(parents=True,exist_ok=False);pd.DataFrame(events).to_csv(path/'events.csv',index=False);(path/'summary.json').write_text(json.dumps(dict(rule=RULE,cost_bps=a.cost_bps,diagnostics=diag,metrics=summarize(events),disclaimer='Event study only, not portfolio CAGR or drawdown. Raw bars and split/corporate actions must be independently reconciled. No automatic pass or live trading.'),indent=2),encoding='utf-8');print('Written',path)
if __name__=='__main__':main()
