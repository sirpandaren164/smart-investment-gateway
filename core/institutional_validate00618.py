"""Matched point-in-time intraday event study. No order routing; no portfolio CAGR claims."""
import argparse,json,math
from pathlib import Path
import pandas as pd,numpy as np
import exchange_calendars as xc
from momentum00616 import context,measure
from momentum_validate00616 import load_bars,outcomes
from institutional00618 import annual_facts,score,RULE

def compare(fs,members,facts,start,end,cost=30,step=30):
    if step<30:raise ValueError('Step >=30 minutes to reduce overlap')
    cal=xc.get_calendar('XNYS');days=cal.sessions_in_range(start,end);events=[];diag=[]
    for i,d in enumerate(days):
        day=str(d.date());m=members.get(day,[]);op,cl=cal.session_open(d),cal.session_close(d);period='development' if i<int(len(days)*.7) else 'holdout';prepared={}
        if len(set(x['symbol'] for x in m))!=len(m):raise ValueError('Duplicate membership')
        for r in m:
            cik=str(r['cik']).zfill(10);obj=facts.get(cik)
            if obj and str(obj.get('cik')).zfill(10)==cik:prepared[r['symbol']]=annual_facts(obj,day)
        for obs in pd.date_range(op+pd.Timedelta(minutes=36,seconds=5),cl-pd.Timedelta(minutes=32),freq=f'{step}min'):
            c=context(obs);pool=[];valid=eligible=0
            for member in m:
                s=member['symbol']
                try:r=measure(fs[s],c);valid+=1
                except (KeyError,ValueError):continue
                if not r or r['risk'].startswith('EXTENDED'):continue
                eligible+=1;r.update(member);a=score(r,prepared.get(s))
                if a:pool.append((r,a))
            cov=valid/max(len(m),1);fcov=len(pool)/max(eligible,1);ok=cov>=.9 and fcov>=.8 and len(pool)>10
            diag.append(dict(day=day,period=period,observed=str(obs),members=len(m),valid=valid,eligible=eligible,scored=len(pool),price_coverage=cov,fund_coverage=fcov,matched=ok))
            if not ok:continue
            for arm,key in [('momentum',lambda x:x[0]['score']),('technical55',lambda x:x[1]['technical']),('sec100',lambda x:x[1]['total'])]:
                for r,a in sorted(pool,key=lambda x:(-key(x),x[0]['symbol']))[:10]:
                    s=r['symbol'];entry,net=outcomes(fs[s],obs,cl,cost);events.append(dict(day=day,period=period,observed=str(obs),arm=arm,symbol=s,entry=entry,filing=prepared[s]['filed'],accession=prepared[s]['accession'],rank_score=key((r,a)),**net))
    return events,diag

def report(events):
    d=pd.DataFrame(events);result=[]
    if d.empty:return result
    for period,g in d.groupby('period'):
        for h in (5,15,30):
            k=f'net{h}';n=g.groupby(['observed','arm'])[k].count().unstack();valid=n.index[(n==10).all(axis=1)&(n.shape[1]==3)];q=g[g.observed.isin(valid)].copy();q['loss']=(q[k]<0).astype(float)
            if q.empty:continue
            agg=q.groupby(['day','observed','arm']).agg(net=(k,'mean'),loss=('loss','mean')).reset_index();daily=agg.groupby(['day','arm'])[['net','loss']].mean().unstack();days=len(daily);row=dict(period=period,horizon=h,matched_cutoffs=len(valid),dropped_cutoffs=int(len(n)-len(valid)),days=days,arms={})
            for a in ('momentum','technical55','sec100'):
                x=q[q.arm==a];row['arms'][a]=dict(events=len(x),mean_net_pct=float(x[k].mean()),loss_rate=float(x.loss.mean()),day_mean_net_pct=float(daily['net'][a].mean()))
            for b in ('momentum','technical55'):
                delta=daily['net']['sec100']-daily['net'][b];loss=daily['loss']['sec100']-daily['loss'][b];ci=None;lci=None
                if days>=20:
                    rng=np.random.default_rng(618);idx=rng.integers(0,days,(2000,days));ci=np.quantile(delta.to_numpy()[idx].mean(axis=1),[.025,.975]).tolist();lci=np.quantile(loss.to_numpy()[idx].mean(axis=1),[.025,.975]).tolist()
                row['vs_'+b]=dict(net_delta_pct=float(delta.mean()),loss_rate_delta=float(loss.mean()),net_ci95=ci,loss_ci95=lci)
            result.append(row)
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--bars',required=True);p.add_argument('--membership',required=True);p.add_argument('--sec-dir',required=True);p.add_argument('--start',required=True);p.add_argument('--end',required=True);p.add_argument('--cost-bps',type=float,default=30);p.add_argument('--step',type=int,default=30);p.add_argument('--output',required=True);a=p.parse_args()
    if not 0<=a.cost_bps<=1000:p.error('invalid costs')
    fs=load_bars(a.bars);m=pd.read_csv(a.membership,dtype=str,keep_default_na=False);required={'date','symbol','sector','cik'}
    if not required.issubset(m):p.error('membership date,symbol,sector,cik required')
    if not m.cik.str.fullmatch(r'\d{1,10}').all():p.error('CIK required; historical ticker mapping reviewed')
    facts={}
    for cik in set(m.cik.str.zfill(10)):
        path=Path(a.sec_dir)/('CIK'+cik+'.json')
        if path.is_file():facts[cik]=json.loads(path.read_text(encoding='utf-8'))
    events,diag=compare(fs,{day:g.to_dict('records') for day,g in m.groupby('date')},facts,a.start,a.end,a.cost_bps,a.step);out=Path(a.output);out.mkdir(parents=True,exist_ok=False);pd.DataFrame(events).to_csv(out/'events.csv',index=False);pd.DataFrame(diag).to_csv(out/'coverage.csv',index=False);(out/'summary.json').write_text(json.dumps(dict(rule=RULE,certification='NOT CERTIFIED',cost_bps=a.cost_bps,results=report(events),note='Matched event study only. Verify source, historical membership, split basis of EPS/shares and raw bars, company facts provenance and coverage; no automatic go-live. No news/market filters in A/B to isolate score effect.'),indent=2),encoding='utf-8');print(out)
if __name__=='__main__':main()
