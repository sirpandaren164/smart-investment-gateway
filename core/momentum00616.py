"""Read-only minute scanner; timestamp gate, explicit feed, isolated audit. No trading."""
import os, sys, time, json, urllib.request, urllib.parse, urllib.error
from pathlib import Path
import pandas as pd
import numpy as np
import exchange_calendars as xc
STEP=pd.Timedelta(minutes=1); MAX_AGE=120; RULE='M16-v1'; COLS=['Open','High','Low','Close','Volume']; ROOT=Path(__file__).resolve().parent

def utc(x=None):
    t=pd.Timestamp.now(tz='UTC') if x is None else pd.Timestamp(x)
    if t.tzinfo is None:raise ValueError('Timezone required')
    return t.tz_convert('UTC')

def context(now=None,lag=0):
    now=utc(now);cal=xc.get_calendar('XNYS');day=cal.date_to_session(pd.Timestamp(now.tz_convert('America/New_York').date()),direction='previous');op,cl=cal.session_open(day),cal.session_close(day)
    if not op<=now<cl:raise ValueError('RTH CLOSED — no live ranking')
    cut=min(cl,(now-pd.Timedelta(seconds=5,minutes=lag)).floor('min'))
    if cut-op<31*STEP:raise ValueError('Need 31 completed RTH minutes')
    prior=[];d=day
    for _ in range(3):
        d=cal.previous_session(d);prior.append((cal.session_open(d),cal.session_close(d)))
    return dict(now=now,day=str(day.date()),open=op,close=cl,cutoff=cut,prior=prior)

def frame(rows):
    if not rows:raise ValueError('No bars')
    idx=[utc(r[0]) for r in rows];f=pd.DataFrame([r[1:] for r in rows],index=idx,columns=COLS).astype(float)
    if f.index.has_duplicates or any(t!=t.floor('min') for t in f.index):raise ValueError('Duplicate/off-grid timestamps')
    return f.sort_index()

def exact(f,op,end):
    z=f.reindex(pd.date_range(op,end-STEP,freq=STEP))
    if len(z)==0 or not np.isfinite(z.to_numpy()).all():raise ValueError('Missing/invalid bars (stale, halted or sparse)')
    if (z[COLS[:4]]<=0).any().any() or (z.Volume<0).any() or (z.High<z[['Open','Close','Low']].max(axis=1)).any() or (z.Low>z[['Open','Close','High']].min(axis=1)).any():raise ValueError('Invalid OHLCV')
    return z

def measure(f,c):
    z=exact(f,c['open'],c['cutoff']);n=len(z)
    if n<31:raise ValueError('Insufficient history')
    prev=exact(f,c['prior'][0][1]-STEP,c['prior'][0][1]).Close.iloc[-1];p=float(z.Close.iloc[-1]);day=100*(p/prev-1);m30=100*(p/z.Close.iloc[-31]-1);m5=100*(p/z.Close.iloc[-6]-1)
    vol=float(z.Volume.sum());dollar=float((z.Close*z.Volume).sum());base=[]
    for op,cl in c['prior']:
        if op+n*STEP>cl:continue
        try:base.append(float(exact(f,op,op+n*STEP).Volume.sum()))
        except ValueError:pass
    if len(base)<2 or min(base)<=0:raise ValueError('Insufficient matched volume')
    if vol<=0:raise ValueError('Zero volume')
    rv=vol/np.mean(base);vwap=float((((z.High+z.Low+z.Close)/3)*z.Volume).sum()/vol);dist=100*(p/vwap-1)
    if p<5 or dollar<1e6 or not (0<day<=50) or m30<=0 or rv<1.2 or dist<=0:return None
    extended=day>=8 or m30>=3 or dist>=3
    # Break of prior 20-minute high; exclude current minute; bounded extension.
    breakout=p>float(z.High.iloc[-21:-1].max());early=breakout and not extended and .3<=day<=4 and m5>=.15 and dist<=1.5 and rv>=1.3
    score=45*min(day/8,1)+30*min(m30/3,1)+25*min(rv/3,1)
    es=35*min(m5/1,1)+35*min(rv/3,1)+30*(1-min(dist/1.5,1))
    return dict(price=p,day_pct=float(day),m30=float(m30),m5=float(m5),rvol=float(rv),volume=vol,dollar=dollar,vwap=vwap,score=round(float(score),2),early_score=round(float(es),2),early=bool(early),risk='EXTENDED / NO CHASE' if extended else 'WATCH / CONFIRM',points=[float(x) for x in z.Close],baseline_days=len(base))

def rankings(rows):
    return (sorted(rows,key=lambda r:(-r['score'],-r['day_pct'],r['symbol']))[:10],sorted((r for r in rows if r['early']),key=lambda r:(-r['early_score'],r['symbol']))[:10])

def webull_frames(payload):
    if isinstance(payload,dict) and 'symbol' in payload:payload=[payload]
    if not isinstance(payload,list):raise ValueError('Unexpected Webull response schema')
    result={}
    for x in payload:
        s=x['symbol'];rows=[]
        if s in result:raise ValueError('Duplicate symbol')
        for b in x['result']:
            if b.get('trading_sessions')!='RTH':continue
            t=b['time'];t=pd.to_datetime(int(t),unit='ms' if len(str(t))>=13 else 's',utc=True) if str(t).isdigit() else utc(t)
            rows.append([t,b['open'],b['high'],b['low'],b['close'],b['volume']])
        try:result[s]=frame(rows)
        except ValueError:continue
    return result

def webull_client(key, secret):
    # Thailand production OpenAPI; explicit US override for US-issued credentials only.
    from webull.core.client import ApiClient
    from webull.data.data_client import DataClient
    region=os.environ.get('M16_WEBULL_REGION','th').strip().lower()
    endpoints={'th':'api.webull.co.th','us':'api.webull.com'}
    if region not in endpoints:raise ValueError('M16_WEBULL_REGION must be th or us')
    client=ApiClient(key,secret,region);client.add_endpoint(region,endpoints[region]);return DataClient(client)

class Provider:
    def __init__(self,kind):
        self.kind=kind;self.last=0
        if kind=='WEBULL':
            key=os.environ.get('M16_WEBULL_KEY');secret=os.environ.get('M16_WEBULL_SECRET')
            if not key or not secret:raise ValueError('Enter Webull OpenAPI credentials (Thailand default)')
            self.client=webull_client(key,secret)
        elif kind=='ALPACA SIP':
            key=os.environ.get('M16_ALPACA_KEY');secret=os.environ.get('M16_ALPACA_SECRET')
            if not key or not secret:raise ValueError('Enter Alpaca SIP API credentials')
            self.headers={'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret}
        else:raise ValueError('Unsupported provider')
    def throttle(self):
        time.sleep(max(0,.5-(time.monotonic()-self.last)));self.last=time.monotonic()
    def get(self,symbols,c):
        self.throttle()
        if self.kind=='WEBULL':
            res=self.client.market_data.get_batch_history_bar(symbols,'US_STOCK','M1',1650)
            if res.status_code!=200:raise ValueError('Webull HTTP '+str(res.status_code)+' — verify entitlement')
            return webull_frames(res.json())
        # Alpaca explicitly requests consolidated SIP, not IEX or delayed fallback.
        params=dict(symbols=','.join(symbols),timeframe='1Min',start=c['prior'][-1][0].isoformat(),end=c['cutoff'].isoformat(),limit=10000,adjustment='raw',feed='sip',sort='asc');allrows={};seen=set()
        for _ in range(30):
            req=urllib.request.Request('https://data.alpaca.markets/v2/stocks/bars?'+urllib.parse.urlencode(params),headers=self.headers)
            self.throttle()
            try:
                with urllib.request.urlopen(req,timeout=15) as r:obj=json.load(r)
            except urllib.error.HTTPError as e:raise ValueError('Alpaca HTTP '+str(e.code)+' — verify SIP entitlement') from None
            for s,bs in (obj.get('bars') or {}).items():
                allrows.setdefault(s,[]).extend([[b['t'],b['o'],b['h'],b['l'],b['c'],b['v']] for b in bs])
            token=obj.get('next_page_token')
            if not token:break
            if token in seen:raise ValueError('Repeated pagination token')
            seen.add(token);params['page_token']=token
        else:raise ValueError('Pagination budget exceeded')
        out={}
        for s,rows in allrows.items():
            try:out[s]=frame(rows)
            except ValueError:pass
        return out

def universe(n):
    from hunter0063 import parse_csv, select, URL, CACHE
    # Separate cache; same current universe selection as 006.15.
    day=utc().date().isoformat();path=ROOT/'momentum16_universe.json'
    for p in (path,CACHE/'universe.json'):
        try:
            obj=json.loads(p.read_text(encoding='utf-8'))
            if obj['retrieved']==day:return select(obj['rows'],n)
        except Exception:pass
    req=urllib.request.Request(URL,headers={'User-Agent':'SmartInvestmentBot/006.16'})
    with urllib.request.urlopen(req,timeout=15) as r:rows=parse_csv(r.read(1000000).decode('utf-8-sig'))
    path.write_text(json.dumps(dict(retrieved=day,rows=rows)),encoding='utf-8');return select(rows,n)

def scan(n,kind,emit,provider=None,universe_rows=None,now=None,clock=utc,audit=True):
    c=context(now);provider=provider or Provider(kind);rows=universe(n) if universe_rows is None else universe_rows;valid=0;out=[];errors={};total=len(rows)
    if not total:raise ValueError('Empty universe')
    for i in range(0,total,20):
        if (clock()-c['cutoff']).total_seconds()>MAX_AGE:raise ValueError('Scan exceeded freshness budget — reduce universe')
        group=rows[i:i+20];syms=[r['symbol'] for r in group];fs=provider.get(syms,c)
        for r in group:
            try:
                z=measure(fs[r['symbol']],c);valid+=1
                if z:out.append(dict(z,**r))
            except (ValueError,KeyError) as e:errors[r['symbol']]=str(e)[:100]
        emit(dict(type='progress',done=min(i+20,total),total=total,valid=valid,qualified=len(out)))
    end=clock();age=(end-c['cutoff']).total_seconds();coverage=valid/total
    if not (0<=age<=MAX_AGE) or end>=c['close']:raise ValueError('Expired scan or session closed — no ranking')
    if coverage<.90:raise ValueError(f'Coverage {coverage:.0%} below 90% — no ranking (check entitlement / timestamp)')
    top,early=rankings(out);result=dict(type='result',rule=RULE,day=c['day'],cutoff=str(c['cutoff']),observed=str(end),now=str(c['now']),complete=False,source=kind,age=round(age,1),total=total,valid=valid,qualified=len(out),errors=errors,rows=top,early_rows=early,universe=[r['symbol'] for r in rows])
    if kind=='WEBULL':result['webull_region']=os.environ.get('M16_WEBULL_REGION','th').strip().lower()
    if audit:
        # Append-only observations, not fills; separate from existing trading ledgers.
        log=ROOT/'momentum16_forward.jsonl';rec={**result,'rows':[{k:v for k,v in r.items() if k!='points'} for r in top],'early_rows':[{k:v for k,v in r.items() if k!='points'} for r in early]}
        with log.open('a',encoding='utf-8') as f:f.write(json.dumps(rec,allow_nan=False,ensure_ascii=True)+'\n')
    return result

def main():
    def emit(x):print(json.dumps(x,ensure_ascii=True,allow_nan=False),flush=True)
    try:emit(scan(int(sys.argv[1]),sys.argv[2],emit))
    except Exception as e:
        # Avoid logging raw SDK exceptions, which may contain auth headers.
        emit(dict(type='error',message=str(e)[:250] if type(e) is ValueError else type(e).__name__+' — check provider / credentials / network'))
if __name__=='__main__':main()
