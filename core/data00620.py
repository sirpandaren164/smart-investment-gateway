"""Historical only. No live signal, broker orders or changes to other ledgers."""
import csv, json, time, re, hashlib, urllib.request, urllib.parse, urllib.error, os
from pathlib import Path
from datetime import date,timedelta
import pandas as pd
import numpy as np
import exchange_calendars as xc
from momentum00616 import utc, context, frame, measure, rankings, STEP, exact
COLS=['symbol','timestamp','open','high','low','close','volume']

def sessions(start,end):
    cal=xc.get_calendar('XNYS'); days=cal.sessions_in_range(start,end)
    if not len(days): raise ValueError('No RTH sessions')
    return cal,days

def reference(now=None):
    now=utc(now);safe=now-pd.Timedelta(minutes=20);cal=xc.get_calendar('XNYS');d=cal.date_to_session(pd.Timestamp(safe.tz_convert('America/New_York').date()),direction='previous')
    op,cl=cal.session_open(d),cal.session_close(d);cut=min(cl,safe.floor('min'))
    if cut-op<31*STEP:
        d=cal.previous_session(d);op,cl=cal.session_open(d),cal.session_close(d);cut=cl
    return min(cut,cl)-pd.Timedelta(seconds=1) if cut==cl else cut+pd.Timedelta(seconds=5)

def replay(fs,rows,observed):
    # At historical close use the last fully completed minute before close (no forming bar).
    c=context(observed);valid=0;out=[];err={}
    for r in rows:
        s=r['symbol']
        try:
            z=measure(fs[s],c);valid+=1
            if z:out.append(dict(z,**r))
        except (ValueError,KeyError) as e:err[s]=str(e)
    top,early=rankings(out);n=len(rows);ok=n>0 and valid/n>=.90
    return dict(mode='HISTORICAL / NOT LIVE',observed=str(c['now']),cutoff=str(c['cutoff']),total=n,valid=valid,qualified=len(out),rows=top if ok else [],early_rows=early if ok else [],errors=err,coverage_ok=ok)

def yahoo(symbols,emit=lambda x:None):
    import yfinance as yf
    if not 1<=len(symbols)<=25 or not all(re.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,14}',s) for s in symbols):raise ValueError('Yahoo preview supports 1–25 valid symbols only')
    obs=reference();fs={}
    for i,s in enumerate(symbols):
        try:
            f=yf.Ticker(s.replace('.','-')).history(period='5d',interval='1m',auto_adjust=False,prepost=False,actions=False,raise_errors=True,timeout=12)
            fs[s]=frame([[t,*[r[k] for k in ('Open','High','Low','Close','Volume')]] for t,r in f.iterrows() if r.notna().all()])
        except Exception:pass
        emit(f'Yahoo {i+1}/{len(symbols)} • {len(fs)} returned')
    z=replay(fs,[{'symbol':s} for s in symbols],obs);z['source']='Yahoo 1m / at least 20min intentional lag / delay unverified / current watchlist only';return z

def membership(path,start,end):
    _,days=sessions(start,end);expected={str(d.date()) for d in days};m=pd.read_csv(path,dtype=str,keep_default_na=False)
    if not {'date','symbol','sector','cik'}<=set(m):raise ValueError('membership needs date,symbol,sector,cik')
    m=m[m.date.isin(expected)].copy()
    if set(m.date)!=expected:raise ValueError('Missing membership sessions')
    if m.duplicated(['date','symbol']).any() or not m.symbol.str.fullmatch(r'[A-Z0-9][A-Z0-9.\-]{0,14}').all() or not m.cik.str.fullmatch(r'\d{1,10}').all() or (m.sector.str.strip()=='').any():raise ValueError('Invalid/duplicate membership, ticker, CIK or sector')
    return m

def replay_file(path,mem,observed):
    c=context(observed);m=membership(mem,c['day'],c['day']);syms=set(m.symbol);start=c['prior'][-1][0];end=c['cutoff'];parts=[]
    with pd.read_csv(path,usecols=COLS,dtype={'symbol':str,'timestamp':str},chunksize=150000) as reader:
        for d in reader:
            d=d[d.symbol.isin(syms)].copy()
            if not d.timestamp.str.contains(r'(?:Z|[+-]\d\d:\d\d)$',regex=True,na=False).all():raise ValueError('Explicit timezone required in CSV')
            d['timestamp']=pd.to_datetime(d.timestamp,utc=True,errors='raise');d=d[(d.timestamp>=start)&(d.timestamp<end)];parts.append(d)
    if not parts:raise ValueError('No bars')
    d=pd.concat(parts,ignore_index=True);fs={}
    for s,g in d.groupby('symbol'):
        try:fs[s]=frame(g[['timestamp','open','high','low','close','volume']].values.tolist())
        except ValueError:pass
    z=replay(fs,m[['symbol','sector','cik']].to_dict('records'),observed);z['source']='CSV replay / user-supplied provenance';return z

def request(params,headers):
    req=urllib.request.Request('https://data.alpaca.markets/v2/stocks/bars?'+urllib.parse.urlencode(params),headers=headers)
    for i in range(3):
        try:
            with urllib.request.urlopen(req,timeout=30) as r:return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (429,500,502,503,504) or i==2:raise ValueError(f'Alpaca HTTP {e.code} — check API permission / limit') from None
            time.sleep(2**(i+1))
        except (TimeoutError,urllib.error.URLError):
            if i==2:raise ValueError('Alpaca network failure') from None
            time.sleep(2**(i+1))

def download(mem,start,end,out,key,secret,emit=lambda x:None,fetch=request):
    if not key or not secret:raise ValueError('Alpaca credentials required')
    m=membership(mem,start,end);cal,days=sessions(start,end);first=days[0]
    for _ in range(3):first=cal.previous_session(first)
    allsyms=sorted(set(m.symbol));op=cal.session_open(first);cl=cal.session_close(days[-1]);
    if cl>utc()-pd.Timedelta(minutes=20):raise ValueError('End must be a completed session at least 20min old')
    out=Path(out);meta=out.with_suffix(out.suffix+'.json');tmp=out.with_suffix(out.suffix+'.partial')
    if out.exists() or meta.exists() or tmp.exists():raise ValueError('Choose new filename; existing data not overwritten')
    # RTH filtering uses exchange calendar (including early closes), no synthetic bars.
    calendar={str(d.date()):(cal.session_open(d),cal.session_close(d)) for d in cal.sessions_in_range(first,days[-1])};headers={'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret};count=0
    try:
        with tmp.open('x',encoding='utf-8',newline='') as f:
            w=csv.writer(f);w.writerow(COLS)
            for i in range(0,len(allsyms),10):
                group=allsyms[i:i+10];params=dict(symbols=','.join(group),timeframe='1Min',start=op.isoformat(),end=(cl-STEP).isoformat(),limit=10000,adjustment='raw',feed='sip',sort='asc',asof='-');seen=set()
                for page in range(10000):
                    data=fetch(params,headers)
                    for s,bs in (data.get('bars') or {}).items():
                        if s not in group:raise ValueError('Unexpected ticker mapping')
                        for b in bs:
                            t=utc(b['t']);day=str(t.tz_convert('America/New_York').date());bounds=calendar.get(day)
                            if bounds and bounds[0]<=t<bounds[1]:w.writerow([s,t.isoformat(),b['o'],b['h'],b['l'],b['c'],b['v']]);count+=1
                    token=data.get('next_page_token')
                    if not token:break
                    if token in seen:raise ValueError('Repeated page token')
                    seen.add(token);params['page_token']=token;time.sleep(.35)
                    if page%20==0:emit(f'Batch {i//10+1}, page {page+1}, {count:,} RTH rows')
                else:raise ValueError('Page limit exceeded')
                emit(f'Downloaded {min(i+10,len(allsyms))}/{len(allsyms)} symbols | {count:,} rows')
        if not count:raise ValueError('No bars returned')
        os.replace(tmp,out)
        meta.write_text(json.dumps(dict(source='Alpaca SIP raw RTH',start=start,end=end,warmup_start=str(first.date()),retrieved=str(utc()),symbols=allsyms,rows=count,asof='-',membership_sha256=hashlib.sha256(Path(mem).read_bytes()).hexdigest(),certified=False),indent=2),encoding='utf-8')
    except Exception:
        tmp.unlink(missing_ok=True);raise
    return count

def audit(path,mem,start,end,emit=lambda x:None):
    m=membership(mem,start,end);cal,days=sessions(start,end);first=days[0]
    for _ in range(3):first=cal.previous_session(first)
    bounds={str(d.date()):(cal.session_open(d),int((cal.session_close(d)-cal.session_open(d))/STEP)) for d in cal.sessions_in_range(first,days[-1])};syms=set(m.symbol);bits={};bad=dupes=outside=rows=0
    # Compact bitmask per symbol/session, independent of file order and chunk boundaries.
    for chunk in pd.read_csv(path,usecols=COLS,dtype={'symbol':str,'timestamp':str},chunksize=100000):
        rows+=len(chunk);ts=pd.to_datetime(chunk.timestamp,utc=True,errors='coerce');dates=ts.dt.tz_convert('America/New_York').dt.strftime('%Y-%m-%d');nums=chunk[COLS[2:]].apply(pd.to_numeric,errors='coerce').to_numpy();good=np.isfinite(nums).all(axis=1)&(nums[:,:4]>0).all(axis=1)&(nums[:,4]>=0)&(nums[:,1]>=nums[:,[0,2,3]].max(axis=1))&(nums[:,2]<=nums[:,[0,1,3]].min(axis=1))
        for s,t,d,ok,raw in zip(chunk.symbol,ts,dates,good,chunk.timestamp):
            if s not in syms:outside+=1;continue
            if not ok or pd.isna(t) or not re.search(r'(Z|[+-]\d\d:\d\d)$',raw or '') or t!=t.floor('min'):bad+=1;continue
            if d not in bounds:outside+=1;continue
            op,n=bounds[d];j=int((t-op)/STEP)
            if not 0<=j<n:outside+=1;continue
            k=(s,d);b=1<<j;old=bits.get(k,0)
            if old&b:dupes+=1
            bits[k]=old|b
        emit(f'Audit {rows:,} rows • {dupes} duplicate • {bad} invalid')
    stats=[];full=lambda s,d:bits.get((s,d),0)==(1<<bounds[d][1])-1
    for d,g in m.groupby('date'):
        dd=cal.date_to_session(d);prev=[]
        for _ in range(3):dd=cal.previous_session(dd);prev.append(str(dd.date()))
        ready=sum(full(s,d) and sum(full(s,p) for p in prev)>=2 and bool(bits.get((s,prev[0]),0)&(1<<(bounds[prev[0]][1]-1))) for s in g.symbol)
        stats.append(dict(date=d,members=len(g),complete=sum(full(s,d) for s in g.symbol),warmup_ready=ready,coverage=ready/len(g)))
    passed=bad==0 and dupes==0 and all(r['coverage']>=.9 for r in stats)
    return dict(rows=rows,invalid=bad,duplicates=dupes,outside=outside,sessions=len(stats),sessions_90=sum(r['coverage']>=.9 for r in stats),price_gate=passed,days=stats,certified=False,note='Conservative full-session coverage; membership, ticker history, splits, SEC filing vintage and source must be independently reviewed. Not a return test.')
