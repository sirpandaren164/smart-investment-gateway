"""M19 research only: capital-constrained replay of frozen M18 rankings. No broker calls."""
import argparse,json,math,hashlib
from pathlib import Path
import numpy as np
import pandas as pd
import exchange_calendars as xc
from momentum00616 import utc,exact,STEP
from momentum_validate00616 import load_bars
ARMS=('momentum','technical55','sec100'); COSTS=(10,30,60); RULE='M19-v1'; HORIZON=30

def validate(events,coverage):
    c=coverage.copy(); e=events.copy()
    if c.empty: raise ValueError('No coverage records')
    required={'day','period','observed','matched','members','valid','eligible','scored'}
    if not required.issubset(c): raise ValueError('M18 coverage columns missing')
    if not {'day','period','observed','arm','symbol','entry','filing','rank_score'}.issubset(e): raise ValueError('M18 events columns missing')
    c['observed']=c.observed.map(utc); e['observed']=e.observed.map(utc)
    if c.observed.duplicated().any():raise ValueError('Duplicate coverage cutoff')
    if not c.matched.astype(str).str.lower().isin(['true','false']).all():raise ValueError('Invalid matched flag')
    c['matched']=c.matched.astype(str).str.lower()=='true'
    cal=xc.get_calendar('XNYS');days=cal.sessions_in_range(str(c.day.min()),str(c.day.max())); split=int(len(days)*.7); expected={}
    for i,d in enumerate(days):
        day=str(d.date()); period='development' if i<split else 'holdout'
        for t in pd.date_range(cal.session_open(d)+pd.Timedelta(minutes=36,seconds=5),cal.session_close(d)-pd.Timedelta(minutes=32),freq='30min'):
            expected[t]=(day,period)
    if set(c.observed)!=set(expected):raise ValueError('Coverage grid incomplete or nonstandard M18 --step; require every 30-min cutoff')
    for r in c.itertuples():
        if (str(r.day),r.period)!=expected[r.observed]:raise ValueError('Coverage day/period mismatch')
        nums=[float(getattr(r,k)) for k in ('members','valid','eligible','scored')]
        m,v,el,s=nums
        if any(not math.isfinite(x) or x<0 or x!=int(x) for x in nums) or not m>=v>=el>=s:raise ValueError('Invalid coverage counts')
        if r.matched!=(m>0 and v/m>=.9 and el>0 and s/el>=.8 and s>10):raise ValueError('Coverage flag inconsistent')
    groups={t:g for t,g in e.groupby('observed')}
    if set(groups)!=set(c.loc[c.matched,'observed']):raise ValueError('Rankings missing or unqualified cutoff')
    for t,g in groups.items():
        day,period=expected[t]; entry=t.floor('min')+STEP
        if len(g)!=30 or set(g.arm)!=set(ARMS) or not (g.day.astype(str)==day).all() or not (g.period==period).all():raise ValueError('Invalid matched 3-arm group')
        if not all(utc(x)==entry for x in g.entry):raise ValueError('Non-next-minute entry')
        if g.symbol.isna().any() or (g.symbol.astype(str).str.strip()=='').any():raise ValueError('Missing symbol')
        if not np.isfinite(pd.to_numeric(g.rank_score).to_numpy()).all():raise ValueError('Invalid score')
        if not all(pd.Timestamp(x).date()<pd.Timestamp(day).date() for x in g.filing):raise ValueError('Non point-in-time filing date')
        for a,h in g.groupby('arm'):
            if len(h)!=10 or h.symbol.duplicated().any():raise ValueError('Need ten unique names per arm')
    return c.sort_values('observed'),groups

def costs_ok(capital,bps,fee):
    if not all(math.isfinite(x) for x in (capital,bps,fee)) or not (capital>0 and 0<=bps<=1000 and fee>=0):raise ValueError('Invalid economic assumptions')

def basket(frames, symbols, entry, cash, bps, fee, fractional):
    # Frozen equal budget (1/10); never reuse leftover funds or substitute a name.
    side=bps/20000; alloc=cash/10; exit=entry+HORIZON*STEP; deals=[]; paths=[]; paid=0.; spent=0.; turnover=0.
    for s in symbols:
        if s not in frames:raise ValueError(f'Missing bars: {s} {entry}')
        try:z=exact(frames[s],entry,exit+STEP)
        except ValueError as exc:raise ValueError(f'Missing/invalid execution bars: {s} {entry}; run invalid, not skipped') from exc
        a=float(z.Open.iloc[0]);b=float(z.Open.iloc[-1]);buy=a*(1+side);sell=b*(1-side)
        # Ex ante reserve both fixed fees; floor shares (fractional assumption is 0.000001).
        unit=1000000 if fractional else 1
        qty=max(0, math.floor(max(0,alloc-2*fee)/buy*unit)/unit)
        if qty==0:continue
        debit=qty*buy+fee;credit=qty*sell-fee
        if credit<0:raise ValueError('Exit proceeds below assumed fee; configuration invalid')
        spent+=debit;paid+=qty*(buy-a+b-sell)+2*fee;turnover+=qty*(buy+sell)
        paths.append(qty*z.Close.iloc[:-1].to_numpy())
        deals.append(dict(symbol=s,entry=str(entry),exit=str(exit),qty=qty,raw_buy=a,raw_sell=b,fill_buy=buy,fill_sell=sell,spent=debit,proceeds=credit,net=credit-debit,cost=qty*(buy-a+b-sell)+2*fee))
    reserve=cash-spent
    if reserve < -1e-7:raise ValueError('Cash exceeded')
    end=reserve+sum(x['proceeds'] for x in deals)
    # Mark at minute close, after entry costs; final value after exit costs.
    marks=[cash,reserve+sum(x['qty']*x['raw_buy'] for x in deals)]
    marks.extend((reserve+np.sum(paths,axis=0)).tolist() if paths else [cash]*HORIZON);marks.append(end)
    return end,deals,marks,paid,turnover

def run(frames,events,coverage,capital=1000,fee=0,fractional=True,costs=COSTS):
    c,groups=validate(events,coverage);results=[];nav=[];trades=[]
    for bps in costs:
        costs_ok(capital,bps,fee)
        for period,pc in c.groupby('period',sort=False):
            for arm in ARMS:
                cash=peak=capital;dd=0.;paid=turn=0.;wins=losses=n=skipped=0;exposures=[];prev_exit=None;daily=[]
                for day,g in pc.groupby('day',sort=True):
                    initial=cash
                    for r in g.itertuples():
                        if not r.matched:continue
                        entry=r.observed.floor('min')+STEP
                        if prev_exit is not None and entry<prev_exit:raise ValueError('Overlapping basket')
                        prev_exit=entry+HORIZON*STEP
                        syms=sorted(groups[r.observed].loc[lambda x:x.arm==arm,'symbol'].astype(str))
                        before=cash;cash,deals,marks,cost,volume=basket(frames,syms,entry,cash,bps,fee,fractional)
                        paid+=cost;turn+=volume;skipped+=10-len(deals);n+=len(deals);wins+=sum(x['net']>0 for x in deals);losses+=sum(x['net']<0 for x in deals)
                        exposures.append(sum(x['spent'] for x in deals)/before if before>0 else 0)
                        for value in marks:peak=max(peak,value);dd=max(dd,1-value/peak)
                        trades.extend(dict(period=period,arm=arm,bps=bps,day=day,**x) for x in deals)
                    ret=cash/initial-1 if initial>0 else 0;daily.append(ret);nav.append(dict(period=period,arm=arm,bps=bps,day=day,nav=cash,daily_return=ret))
                days=len(daily);a=np.array(daily);qual=pc.groupby('day').matched.any();matched=int(pc.matched.sum());total=len(pc)
                results.append(dict(period=period,arm=arm,bps=bps,days=days,matched_days=int(qual.sum()),cutoffs=total,matched_cutoffs=matched,coverage=matched/total,nav=cash,net_profit=cash-capital,return_pct=100*(cash/capital-1),annualized_pct=100*((cash/capital)**(252/days)-1) if days>=60 and cash>0 else None,max_dd_pct=100*dd,trades=n,win_rate=wins/n if n else None,loss_rate=losses/n if n else None,skipped_unaffordable=skipped,cost=paid,turnover=turn,mean_deployed_pct=100*float(np.mean(exposures)) if exposures else 0,sharpe_daily=float(np.sqrt(252)*a.mean()/a.std(ddof=1)) if days>=60 and a.std(ddof=1)>0 else None))
    return results,nav,trades

def comparisons(nav):
    d=pd.DataFrame(nav); out=[]
    if d.empty:return out
    for (period,bps),g in d.groupby(['period','bps']):
        p=g.pivot(index='day',columns='arm',values='daily_return').sort_index();n=len(p)
        for base in ('momentum','technical55'):
            diff=(p.sec100-p[base]).to_numpy();ci=None
            if n>=60:
                rng=np.random.default_rng(619);k=math.ceil(n/5);starts=rng.integers(0,n-4,(2000,k));idx=(starts[:,:,None]+np.arange(5)).reshape(2000,-1)[:,:n];ci=(100*np.quantile(diff[idx].mean(axis=1),[.025,.975])).tolist()
            out.append(dict(period=period,bps=int(bps),against=base,days=n,mean_daily_delta_pp=100*float(diff.mean()),block5_ci95_pp=ci))
    return out

def execute(bars,m18,output,capital=1000,fee=0,fractional=True,source='UNVERIFIED'):
    m18=Path(m18);out=Path(output)
    # No overwrite; only research outputs, independent from broker/ledger.
    if out.exists():raise ValueError('Output folder already exists; choose new name')
    meta=json.loads((m18/'summary.json').read_text(encoding='utf-8'))
    if meta.get('rule')!='M18-v1':raise ValueError('Require M18-v1 source summary')
    e=pd.read_csv(m18/'events.csv',dtype={'symbol':str,'day':str,'filing':str});c=pd.read_csv(m18/'coverage.csv',dtype={'day':str});fs=load_bars(bars)
    results,nav,trades=run(fs,e,c,capital,fee,fractional);comp=comparisons(nav)
    out.mkdir(parents=True,exist_ok=False)
    def sha(p):
        h=hashlib.sha256()
        with open(p,'rb') as f:
            for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
        return h.hexdigest()
    summary=dict(rule=RULE,certification='NOT CERTIFIED / NO LIVE',source=source,capital=capital,fixed_fee_per_order=fee,fractional=fractional,holding_minutes=30,results=results,comparisons=comp,input_sha256={str(p.name):sha(p) for p in (Path(bars),m18/'events.csv',m18/'coverage.csv',m18/'summary.json')},note='Gross raw bars, 10/30/60 bps round trip variable cost plus fixed fees. Matched SEC-eligible universe only. Independent 70/30 periods; cash on unmatched windows; missing execution bars invalidate run. No tax/FX, feed subscriptions, actual spreads, market impact or real fills. Source label not certification.')
    (out/'economic_summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False),encoding='utf-8');pd.DataFrame(results).to_csv(out/'metrics.csv',index=False);pd.DataFrame(nav).to_csv(out/'daily_nav.csv',index=False);pd.DataFrame(trades).to_csv(out/'trades.csv',index=False);return summary

def main():
    p=argparse.ArgumentParser();p.add_argument('--bars',required=True);p.add_argument('--m18',required=True);p.add_argument('--output',required=True);p.add_argument('--capital',type=float,default=1000);p.add_argument('--fee',type=float,default=0);p.add_argument('--whole-shares',action='store_true');p.add_argument('--source',default='UNVERIFIED');a=p.parse_args();execute(a.bars,a.m18,a.output,a.capital,a.fee,not a.whole_shares,a.source);print(a.output)
if __name__=='__main__':main()
