"""Mobile gateway. Read-only data, private access token, no order route."""
import os,sys,json,time,hmac,threading,re,math,zlib,copy
from collections import OrderedDict
from urllib.error import HTTPError, URLError
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlparse
sys.path.insert(0,str(Path(__file__).parent/'core'))
import momentum00616 as m
import institutional00618 as inst
import data00620 as replay
import pandas as pd
ROOT=Path(__file__).parent/'static'; lock=threading.BoundedSemaphore(2)
KEY=os.environ.get('ALPACA_KEY','');SECRET=os.environ.get('ALPACA_SECRET','')
def alpaca(symbols,c,feed):
    if not KEY or not SECRET: raise ValueError('ตั้ง ALPACA_KEY / ALPACA_SECRET ใน Cloud ก่อน')
    params=dict(symbols=','.join(symbols),timeframe='1Min',start=c['prior'][-1][0].isoformat(),end=(c['cutoff']-m.STEP).isoformat(),limit=10000,adjustment='raw',feed=feed,sort='asc');out={};seen=set()
    for _ in range(30):
        d=data_call(params)
        for s,rows in d.get('bars',{}).items():out.setdefault(s,[]).extend([[b['t'],b['o'],b['h'],b['l'],b['c'],b['v']] for b in rows])
        token=d.get('next_page_token')
        if not token:break
        if token in seen:raise ValueError('Repeated pagination')
        seen.add(token);params['page_token']=token
    else:raise ValueError('Pagination limit')
    fs={}
    for s,rows in out.items():
        try:fs[s]=m.frame(rows)
        except ValueError:pass
    return fs

def scan(payload):
    syms=list(dict.fromkeys(str(x).strip().upper() for x in payload.get('symbols',[])))
    if not 1<=len(syms)<=25 or not all(re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,14}',s) for s in syms):raise ValueError('เลือก 1–25 หุ้นที่ถูกต้อง')
    mode=payload.get('mode'); rows=[dict(symbol=s) for s in syms]; allsyms=list(dict.fromkeys(syms+inst.BENCH))
    if mode=='YAHOO':
        import yfinance as yf
        obs=replay.reference(); c=m.context(obs);fs={}
        for s in allsyms:
            try:
                d=yf.Ticker(s.replace('.','-')).history(period='5d',interval='1m',auto_adjust=False,prepost=False,actions=False,raise_errors=True,timeout=8)
                fs[s]=m.frame([[t,*[r[k] for k in m.COLS]] for t,r in d.iterrows() if r.notna().all()])
            except Exception:pass
        z=classify(fs,rows,c); z.update(source='Yahoo 1m | intentional lag ≥20min | historical watch only',live=False)
    elif mode in ('IEX','SIP'):
        c=m.context(); fs=alpaca(allsyms,c,mode.lower());z=classify(fs,rows,c);age=(m.utc()-c['cutoff']).total_seconds();live=mode=='SIP' and 0<=age<=120 and m.utc()<c['close'] and z['coverage_ok']
        if mode=='SIP' and not live:z['rows']=[];z['early_rows']=[];z['near_rows']=[]
        z.update(source='Alpaca '+mode+(' | IEX partial-market watch only' if mode=='IEX' else ' | consolidated, entitlement required'),live=live,age=age)
    else:raise ValueError('Unknown mode')
    if not z['coverage_ok']:z['rows']=[];z['early_rows']=[];z['near_rows']=[]
    z['market']=inst.market_context(fs,c);z['mode']=mode;z['symbols']=syms;return z

def inspect(p):
    row=p.get('row',{});symbol=str(row.get('symbol',''));cut=m.utc(p['cutoff']);agent=os.environ.get('SEC_USER_AGENT','');view=p.get('view','Momentum');
    if not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,14}',symbol) or cut>m.utc():raise ValueError('Invalid ticker/cutoff')
    a=annual032(symbol,str(cut.tz_convert('America/New_York').date()));
    # Restrict sector-sensitive scoring unless sector confirmed via current Yahoo metadata.
    sector=''; sector_error=None
    try:
        from momentum_score00617 import get_fundamentals
        sector=get_fundamentals(symbol)['data'].get('sector') or ''
    except Exception:sector_error='Sector unavailable'
    out={'annual':a,'sector':sector,'sector_error':sector_error,'score':None,'news':[], 'news_error':None}
    if sector and a and sector.lower() not in ('financial services','financials','real estate'):
        # User-supplied scan row is research only; no action routing.
        out['score']=inst.score(dict(row,sector=sector),a,view)
    try:out['news']=inst.news(symbol,cut,KEY,SECRET)
    except Exception as e:out['news_error']=str(e)[:120]
    return out

# Mobile 003: full-universe historical SIP scans, fixed snapshot, no live orders.
from functools import lru_cache
from datetime import datetime, timedelta
import urllib.request, urllib.parse
import numpy as np
import hunter0063 as hunter
ROUTES=('/api/scan','/api/inspect','/api/test','/api/hunter/start','/api/hunter/batch','/api/score','/api/hybrid/start','/api/hybrid/batch','/api/smart/start','/api/smart/batch','/api/smart/score','/api/unified/start','/api/unified/status')
UNIVERSE_CACHE=None
LAST_DATA_CALL=0.0
DATA_LOCK=threading.Lock(); UNIVERSE_LOCK=threading.Lock(); SEC_LOCK=threading.RLock(); LAST_SEC=0.0
BUILD_REV='003.5'

class ByteCache:
    # Bound memory on free 512MB instance. Store compressed payloads, no credentials.
    def __init__(self,limit,ttl):
        self.limit=limit;self.ttl=ttl;self.bytes=0;self.items=OrderedDict();self.lock=threading.Lock()
    def get(self,k):
        with self.lock:
            v=self.items.get(k)
            if v is None:return None
            if time.monotonic()-v[0]>self.ttl:
                self.bytes-=len(v[1]);del self.items[k];return None
            self.items.move_to_end(k);blob=v[1]
        return json.loads(zlib.decompress(blob))
    def put(self,k,v):
        blob=zlib.compress(json.dumps(v,ensure_ascii=False,allow_nan=False,default=str,separators=(',',':')).encode(),3)
        if len(blob)>self.limit:return
        with self.lock:
            old=self.items.pop(k,None)
            if old:self.bytes-=len(old[1])
            while self.items and self.bytes+len(blob)>self.limit:
                _,(_,x)=self.items.popitem(last=False);self.bytes-=len(x)
            self.items[k]=(time.monotonic(),blob);self.bytes+=len(blob)

PRIOR_CACHE=ByteCache(24*1024*1024,1800)
BATCH_CACHE=ByteCache(4*1024*1024,600)

def data_call(params):
    global LAST_DATA_CALL
    if not KEY or not SECRET:raise ValueError('ตั้ง ALPACA_KEY / ALPACA_SECRET ใน Render ก่อน')
    req=urllib.request.Request('https://data.alpaca.markets/v2/stocks/bars?'+urllib.parse.urlencode(params),headers={'APCA-API-KEY-ID':KEY,'APCA-API-SECRET-KEY':SECRET})
    # Every attempt (including retries) uses shared 0.65s spacing, <100/minute per process.
    for i in range(3):
        with DATA_LOCK:
            time.sleep(max(0,.65-(time.monotonic()-LAST_DATA_CALL)));LAST_DATA_CALL=time.monotonic()
        try:
            with urllib.request.urlopen(req,timeout=30) as r:return json.load(r)
        except HTTPError as e:
            if e.code not in (429,500,502,503,504) or i==2:raise ValueError('Alpaca HTTP '+str(e.code)+' — check API permission / limit') from None
            wait=2**(i+1)
            try:wait=max(wait,min(60,float(e.headers.get('Retry-After',0))))
            except (TypeError,ValueError):pass
            time.sleep(wait)
        except (TimeoutError,URLError):
            if i==2:raise ValueError('Alpaca network failure') from None
            time.sleep(2**(i+1))

def constituents():
    global UNIVERSE_CACHE
    with UNIVERSE_LOCK:
        if UNIVERSE_CACHE and time.time()-UNIVERSE_CACHE[0]<21600:return UNIVERSE_CACHE[1]
        req=urllib.request.Request(hunter.URL,headers={'User-Agent':'SmartInvestmentMobile/003.4'})
        with urllib.request.urlopen(req,timeout=15) as response:
            rows=hunter.parse_csv(response.read(1000000).decode('utf-8-sig'))
        UNIVERSE_CACHE=(time.time(),rows);return rows

def test_connection():
    out={'build':'003','revision':BUILD_REV,'render':True,'token':True,'alpaca':False,'sec_config':False,'market':'UNKNOWN'}
    try:
        inst.sec_headers(os.environ.get('SEC_USER_AGENT',''));out['sec_config']=True
    except ValueError:pass
    now=m.utc();cal=m.xc.get_calendar('XNYS');d=cal.date_to_session(pd.Timestamp(now.tz_convert('America/New_York').date()),direction='previous')
    out['market']='OPEN' if cal.session_open(d)<=now<cal.session_close(d) else 'CLOSED'
    try:
        end=now-pd.Timedelta(minutes=20);start=end-pd.Timedelta(days=10)
        j=data_call(dict(symbols='SPY',timeframe='1Day',start=start.isoformat(),end=end.isoformat(),feed='sip',limit=20,adjustment='raw'))
        if not j.get('bars',{}).get('SPY'):raise ValueError('SPY historical data empty')
        out['alpaca']=True;out['alpaca_note']='SPY historical SIP returned (not proof of live SIP entitlement)'
    except Exception as e:out['alpaca_note']=str(e)[:160] if isinstance(e,ValueError) else type(e).__name__
    return out

def near_measure(f,c):
    # Separate watch-only relaxed threshold; original M16 qualification unchanged.
    z=m.exact(f,c['open'],c['cutoff']);n=len(z)
    if n<31:raise ValueError('Insufficient history')
    prev=m.exact(f,c['prior'][0][1]-m.STEP,c['prior'][0][1]).Close.iloc[-1];p=float(z.Close.iloc[-1]);day=100*(p/prev-1);m30=100*(p/z.Close.iloc[-31]-1);m5=100*(p/z.Close.iloc[-6]-1)
    vol=float(z.Volume.sum());dollar=float((z.Close*z.Volume).sum());base=[]
    for op,cl in c['prior']:
        if op+n*m.STEP>cl:continue
        try:base.append(float(m.exact(f,op,op+n*m.STEP).Volume.sum()))
        except ValueError:pass
    if len(base)<2 or min(base)<=0 or vol<=0:raise ValueError('Insufficient matched volume')
    rv=vol/np.mean(base);vwap=float((((z.High+z.Low+z.Close)/3)*z.Volume).sum()/vol);dist=100*(p/vwap-1)
    checks={'ราคา ≥ $5':p>=5,'วันบวก':0<day<=50,'30m บวก':m30>0,'RVOL ≥ 1.2':rv>=1.2,'เหนือ VWAP':dist>0,'มูลค่า ≥ $1M':dollar>=1e6}
    failed=[k for k,v in checks.items() if not v]
    if len(failed)!=1 or p<5 or day<=-.5 or day>50 or m30<-.25 or rv<.9 or dist<-.5 or dollar<750000:return None
    score=45*max(0,min(day/8,1))+30*max(0,min(m30/3,1))+25*min(rv/3,1)
    return dict(price=p,day_pct=float(day),m30=float(m30),m5=float(m5),rvol=float(rv),dollar=dollar,vwap=vwap,score=round(float(score),2),early_score=0,early=False,risk='EXTENDED / NO CHASE' if day>=8 or m30>=3 or dist>=3 else 'NEAR / NOT QUALIFIED',missing=failed,points=[float(x) for x in z.Close])

def classify(fs,rows,c):
    valid=0;errors={};qualified=[];near=[]
    for r in rows:
        s=r['symbol']
        try:
            q=m.measure(fs[s],c)
            if q:qualified.append(dict(q,**r))
            else:
                q=near_measure(fs[s],c)
                if q:near.append(dict(q,**r))
            valid+=1
        except (ValueError,KeyError) as e:errors[s]=str(e)[:100]
    top,early=m.rankings(qualified)
    # Keep partial lists for batch merging; final client enforces global coverage.
    return dict(observed=str(c['now']),cutoff=str(c['cutoff']),total=len(rows),valid=valid,qualified=len(qualified),early_count=len([r for r in qualified if r['early']]),rows=top,early_rows=early,near_rows=sorted(near,key=lambda r:(-r['score'],r['symbol']))[:10],near_count=len(near),errors=errors,coverage_ok=bool(rows) and valid/len(rows)>=.9)

def fetch_window033(symbols,op,end,stats):
    chunk={};params=dict(symbols=','.join(symbols),timeframe='1Min',start=op.isoformat(),end=(end-m.STEP).isoformat(),limit=10000,adjustment='raw',feed='sip',sort='asc');seen=set()
    for _ in range(10):
        stats['provider_pages']+=1;j=data_call(params)
        for symbol,rows in j.get('bars',{}).items():
            if symbol not in symbols:raise ValueError('Unexpected symbol mapping')
            if any(not op<=m.utc(b['t'])<end for b in rows):raise ValueError('Provider bar outside requested window')
            chunk.setdefault(symbol,[]).extend([[b['t'],b['o'],b['h'],b['l'],b['c'],b['v']] for b in rows])
        t=j.get('next_page_token')
        if not t:return chunk
        if t in seen:raise ValueError('Repeated pagination token')
        seen.add(t);params['page_token']=t
    raise ValueError('Pagination limit')

def required033(c,i,op,end):
    # First prior needs matched elapsed volume plus previous closing minute only.
    # Other priors require matched elapsed volume if session long enough.
    if i==0:
        n=c['cutoff']-c['open'];cl=c['prior'][0][1]
        return ([(op,op+n)] if op+n<=cl else [])+[(cl-m.STEP,cl)]
    if i<3 and op+(c['cutoff']-c['open'])>c['prior'][i][1]:return []
    return [(op,end)]

def window_ok033(rows,intervals,op,end):
    if not intervals:return True
    try:
        f=m.frame(rows)
        if f.index.min()<op or f.index.max()>=end:return False
        for lo,hi in intervals:m.exact(f,lo,hi)
        return True
    except (ValueError,TypeError,KeyError,IndexError):return False

def sip_frames(symbols,c,fresh=False,stats=None,recover=True):
    out={};windows=[(op,min(cl,op+(c['cutoff']-c['open']))) for op,cl in c['prior']]
    windows[0]=(c['prior'][0][0],c['prior'][0][1]);windows.append((c['open'],c['cutoff']))
    if stats is None:stats={}
    stats.update(prior_hits=0,provider_pages=0,retry_pages=0,retry_symbols=0,recovered_windows=0,retry_failures=0,initial_gap_windows=0,remaining_gap_windows=0)
    for i,(op,end) in enumerate(windows):
        prior=i<len(windows)-1;intervals=required033(c,i,op,end)
        if not intervals:continue
        chunk={};miss=[]
        def key(s):return ('033','sip','raw',s,str(op),str(end),tuple((str(a),str(b)) for a,b in intervals))
        for s in symbols:
            v=PRIOR_CACHE.get(key(s)) if prior and not fresh else None
            if v is not None:chunk[s]=v;stats['prior_hits']+=1
            else:miss.append(s)
        if miss:chunk.update(fetch_window033(miss,op,end,stats))
        good={s:window_ok033(chunk.get(s,[]),intervals,op,end) for s in symbols};gaps=[s for s in symbols if not good[s]]
        stats['initial_gap_windows']+=len(gaps)
        if gaps and recover:
            stats['retry_symbols']+=len(gaps);before=stats['provider_pages']
            try:
                retry=fetch_window033(gaps,op,end,stats)
                for s in gaps:
                    # Replace only with a complete independently validated window from the same feed.
                    # No interpolation, forward fill, cross-feed blending or synthetic volume.
                    v=retry.get(s,[])
                    if window_ok033(v,intervals,op,end):chunk[s]=v;good[s]=True;stats['recovered_windows']+=1
            except (ValueError,TimeoutError,URLError):stats['retry_failures']+=1
            finally:stats['retry_pages']+=stats['provider_pages']-before
        for s in symbols:
            v=chunk.get(s,[])
            ok=good[s]
            if not ok:stats['remaining_gap_windows']+=1
            if prior and ok:PRIOR_CACHE.put(key(s),v)
            if v:out.setdefault(s,[]).extend(v)
    fs={}
    for symbol,rows in out.items():
        try:fs[symbol]=m.frame(rows)
        except ValueError:pass
    return fs

def diagnose033(f,c):
    if f is None:return 'No usable symbol bars'
    try:m.exact(f,c['open'],c['cutoff'])
    except ValueError as e:return 'Current session: '+str(e)
    try:m.exact(f,c['prior'][0][1]-m.STEP,c['prior'][0][1])
    except ValueError as e:return 'Previous close: '+str(e)
    return 'RVOL baseline / other validation'

def hunter_start():
    rows=constituents();obs=replay.reference();c=m.context(obs)
    return dict(build='003',revision=BUILD_REV,symbols=rows,observed=str(c['now']),cutoff=str(c['cutoff']),source=hunter.SOURCE,mode='DELAYED_SIP')

def hunter_batch(p):
    obs=m.utc(p['observed']);now=m.utc()
    if obs>replay.reference(now) or now-obs>pd.Timedelta(days=7):raise ValueError('Snapshot outside historical window')
    c=m.context(obs);allrows={r['symbol']:r for r in constituents()};syms=p['symbols']
    if not isinstance(syms,list) or not 1<=len(syms)<=25 or len(set(syms))!=len(syms) or any(s not in allrows for s in syms):raise ValueError('Invalid batch')
    bench=p.get('benchmark') is True;fresh=p.get('fresh') is True;recover=p.get('recover',True) is True
    key=(str(c['cutoff']),tuple((s,allrows[s].get('sector','')) for s in syms),bench,recover)
    z=BATCH_CACHE.get(key) if not fresh else None
    if z is not None:
        z['observed']=str(c['now']);z['speed']={'batch_hit':1,'prior_hits':0,'provider_pages':0};return z
    stats={};fs=sip_frames(list(dict.fromkeys(syms+(inst.BENCH if bench else []))),c,fresh=fresh,stats=stats,recover=recover)
    z=classify(fs,[allrows[s] for s in syms],c)
    z['diagnostics']={s:diagnose033(fs.get(s),c) for s in z['errors']}
    if bench:z['market']=inst.market_context(fs,c)
    z.update(source='Alpaca SIP historical ≥20min | WATCH ONLY',live=False,mode='DELAYED_SIP',symbols=syms)
    z['speed']=dict(stats,batch_hit=0)
    # Full valid batch only; don't hide failed coverage or missing benchmark data.
    if z['valid']==z['total'] and (not bench or (z['market'].get('spy') and z['market'].get('coverage')==len(inst.BENCH)-1)):BATCH_CACHE.put(key,z)
    return z

@lru_cache(maxsize=4)
def sec_map032(agent,bucket):
    return sec_json032('https://www.sec.gov/files/company_tickers.json',agent)

def sec_json032(url,agent):
    global LAST_SEC
    with SEC_LOCK:
        time.sleep(max(0,.5-(time.monotonic()-LAST_SEC)));LAST_SEC=time.monotonic()
    return inst.request_json(url,inst.sec_headers(agent))

@lru_cache(maxsize=256)
def cached_annual(symbol,day,bucket):
    agent=os.environ.get('SEC_USER_AGENT','');mapping=sec_map032(agent,bucket)
    matches=[r for r in mapping.values() if str(r['ticker']).upper()==symbol.replace('.','-').upper()]
    if len(matches)!=1:raise ValueError('SEC ticker mapping missing/ambiguous')
    cik=str(matches[0]['cik_str']).zfill(10)
    raw=sec_json032('https://data.sec.gov/api/xbrl/companyfacts/CIK'+cik+'.json',agent)
    if str(raw.get('cik')).zfill(10)!=cik:raise ValueError('CIK mismatch')
    return inst.annual_facts(raw,day)

def annual032(symbol,day):
    # Single flight for overlapping candidates/views. Recompute price-dependent scores each time.
    with SEC_LOCK:return cached_annual(symbol,day,int(time.time()//21600))

def score_candidate(p):
    row=p['row'];s=row['symbol'];cut=m.utc(p['cutoff']);view=p.get('view','Momentum')
    if not re.fullmatch(r'[A-Z][A-Z0-9.\-]{0,14}',s) or cut>m.utc() or view not in ('Momentum','Early Breakout','Near Miss'):raise ValueError('Invalid score request')
    sector=''
    try:sector=next((r['sector'] for r in constituents() if r['symbol']==s),'')
    except Exception:pass
    if not sector:
        try:
            from momentum_score00617 import get_fundamentals
            sector=get_fundamentals(s)['data'].get('sector') or ''
        except Exception:pass
    a=annual032(s,str(cut.tz_convert('America/New_York').date()))
    sc=None
    if sector and sector.lower() not in ('financials','financial services','real estate') and a:
        sc=inst.score(dict(row,sector=sector),a,'Momentum' if view=='Near Miss' else view)
        if sc and view=='Near Miss' and sc['label']!='NO CHASE':sc['label']='NEAR / NOT QUALIFIED'
    return dict(score=sc,annual=a,sector=sector,source='SEC annual 10-K as filed; valuation proxy; split basis not independently verified')

# 003.4: two-stage same-feed screening, separate original Windows EOD value review.
import smart_entry034 as smart034
from portfolio006 import metrics as eod_metrics034
FAST_CACHE034=ByteCache(4*1024*1024,600)
DAILY_CACHE034=ByteCache(4*1024*1024,21600)
FIVE034=pd.Timedelta(minutes=5)
YAHOO_DAILY_LOCK034=threading.Lock()

def hybrid_start034():
    a=hunter_start();c=m.context(m.utc(a['observed']));cut=c['cutoff'].floor('5min')
    if cut-c['open']<7*FIVE034:raise ValueError('Need 35 completed minutes for hybrid screening; retry later or full scan')
    obs=cut+pd.Timedelta(seconds=5);c=m.context(obs)
    a.update(observed=str(obs),cutoff=str(c['cutoff']),mode='HYBRID_SIP',screen='5Min');return a

def batch_symbols034(p,limit):
    allrows={r['symbol']:r for r in constituents()};syms=p['symbols']
    if not isinstance(syms,list) or not 1<=len(syms)<=limit or len(set(syms))!=len(syms) or any(s not in allrows for s in syms):raise ValueError('Invalid batch')
    return syms,allrows

def fetch5_034(syms,op,end,stats):
    params=dict(symbols=','.join(syms),timeframe='5Min',start=op.isoformat(),end=(end-FIVE034).isoformat(),limit=10000,adjustment='raw',feed='sip',sort='asc');chunk={};seen=set()
    for _ in range(10):
        stats['provider_pages']+=1;j=data_call(params)
        for s,rows in j.get('bars',{}).items():
            if s not in syms:raise ValueError('Unexpected symbol')
            if any(not op<=m.utc(b['t'])<end or m.utc(b['t'])!=m.utc(b['t']).floor('5min') for b in rows):raise ValueError('Invalid 5m timestamp')
            chunk.setdefault(s,[]).extend([[b['t'],b['o'],b['h'],b['l'],b['c'],b['v']] for b in rows])
        t=j.get('next_page_token')
        if not t:return chunk
        if t in seen:raise ValueError('Repeated pagination')
        seen.add(t);params['page_token']=t
    raise ValueError('5m pagination limit')

def exact5_034(rows,op,end):
    f=m.frame(rows);idx=pd.date_range(op,end-FIVE034,freq=FIVE034);z=f.reindex(idx)
    if len(z)!=len(f) or not len(z) or not np.isfinite(z.to_numpy()).all():raise ValueError('Missing/invalid 5m bars')
    if (z[m.COLS[:4]]<=0).any().any() or (z.Volume<0).any() or (z.High<z[['Open','Close','Low']].max(axis=1)).any() or (z.Low>z[['Open','Close','High']].min(axis=1)).any():raise ValueError('Invalid 5m OHLCV')
    return z

def coarse034(current,previous,c):
    z=exact5_034(current,c['open'],c['cutoff']);cl=c['prior'][0][1];prev=float(exact5_034(previous,cl-FIVE034,cl).Close.iloc[-1]);price=float(z.Close.iloc[-1]);vol=float(z.Volume.sum())
    if vol<=0 or len(z)<7:raise ValueError('Insufficient 5m volume/history')
    day=100*(price/prev-1);m30=100*(price/z.Close.iloc[-7]-1);m5=100*(price/z.Close.iloc[-2]-1);dollar=float((z.Close*z.Volume).sum());vwap=float((((z.High+z.Low+z.Close)/3)*z.Volume).sum()/vol);dist=100*(price/vwap-1)
    # Loose screen only; no RVOL claim. Separate early proxy keeps modest breakouts in pool.
    if price<5 or dollar<750000 or day>50:return None
    clip=lambda v:max(0.,min(1.,v))
    momentum=50*clip(day/8)+35*clip(m30/3)+15*clip((math.log10(dollar)-6)/2)
    early=30*clip(m5/.7)+25*clip(m30/1.5)+20*clip(1-abs(dist-.65)/2)+15*clip(1-abs(day-1.5)/4)+10*(price>float(z.High.iloc[-5:-1].max()))
    return dict(price=price,coarse_momentum=round(momentum,4),coarse_early=round(early,4),day_pct=day,m30=m30,m5=m5)

def hybrid_batch034(p):
    obs=m.utc(p['observed']);now=m.utc()
    if obs>replay.reference(now) or now-obs>pd.Timedelta(days=7):raise ValueError('Snapshot outside historical window')
    c=m.context(obs)
    if c['cutoff']!=c['cutoff'].floor('5min'):raise ValueError('Hybrid cutoff not aligned')
    syms,allrows=batch_symbols034(p,50);key=(str(c['cutoff']),tuple(syms));cached=FAST_CACHE034.get(key) if not p.get('fresh') else None
    if cached is not None:cached['speed']={'provider_pages':0,'batch_hit':1};return cached
    stats={'provider_pages':0,'batch_hit':0};cl=c['prior'][0][1];prev=fetch5_034(syms,cl-FIVE034,cl,stats);curr=fetch5_034(syms,c['open'],c['cutoff'],stats);rows=[];err={};valid=0
    for s in syms:
        try:
            q=coarse034(curr.get(s,[]),prev.get(s,[]),c);valid+=1
            if q:rows.append(dict(q,**allrows[s]))
        except (ValueError,KeyError,IndexError) as e:err[s]=str(e)[:120]
    out=dict(symbols=syms,total=len(syms),valid=valid,cutoff=str(c['cutoff']),rows=rows,errors=err,speed=stats)
    if valid==len(syms):FAST_CACHE034.put(key,out)
    return out

def smart_start034():
    rows=constituents();now=m.utc();cal=m.xc.get_calendar('XNYS');safe=now-pd.Timedelta(minutes=20);d=cal.date_to_session(pd.Timestamp(safe.tz_convert('America/New_York').date()),direction='previous')
    if safe<cal.session_close(d):d=cal.previous_session(d)
    return dict(revision=BUILD_REV,symbols=rows,day=str(d.date()),cutoff=str(cal.session_close(d)),source='Yahoo daily EOD (Windows 006.3) + SEC TTM (006.5), watch only')

def smart_batch034(p):
    from datetime import date
    day=date.fromisoformat(p['day']);latest=smart_start034()['day']
    if p['day']!=latest:raise ValueError('EOD session changed; rescan')
    syms,allrows=batch_symbols034(p,25);key=(str(day),tuple(syms));z=DAILY_CACHE034.get(key) if not p.get('fresh') else None
    if z is not None:return z
    # yfinance download has had process-global state in some releases. Serialize daily batches.
    with YAHOO_DAILY_LOCK034:stats,errors=hunter.batch(syms,day)
    rank=hunter.rank([allrows[s] for s in syms],stats)
    out=dict(symbols=syms,day=str(day),valid=len(stats),total=len(syms),rows=rank,errors=errors)
    if len(stats)==len(syms):DAILY_CACHE034.put(key,out)
    return out

@lru_cache(maxsize=1024)
def smart_fund034(symbol,day,bucket):
    agent=os.environ.get('SEC_USER_AGENT','');mapping=sec_map032(agent,bucket);matches=[r for r in mapping.values() if str(r['ticker']).upper()==symbol.replace('.','-').upper()]
    if len(matches)!=1:raise ValueError('SEC ticker mapping missing/ambiguous')
    cik=str(matches[0]['cik_str']).zfill(10);raw=sec_json032('https://data.sec.gov/api/xbrl/companyfacts/CIK'+cik+'.json',agent)
    if str(raw.get('cik')).zfill(10)!=cik:raise ValueError('CIK mismatch')
    return dict(smart034.summarize(symbol,raw,day),asof=day)

def smart_score034(p):
    row=p['row'];day=p['day'];s=row['symbol'];allrows={r['symbol']:r for r in constituents()}
    if day!=smart_start034()['day'] or s not in allrows or row.get('date')!=day:raise ValueError('Invalid EOD row')
    with SEC_LOCK:a=smart_fund034(s,day,int(time.time()//21600))
    f=smart034.evaluate(dict(row,sector=allrows[s]['sector']),a,day)
    return dict(fund=f,period=a.get('period'),filed=a.get('filed'),source='Original Windows 006.5 quality/value screen, TTM EPS approximate; share basis unverified')


from unified035 import Service

def fund035(s,day):
    return smart_fund034(s,day,int(time.time()//21600))
UNIFIED035=Service(smart_start034,smart_batch034,fund035)

def unified_start035(p):return UNIFIED035.begin(bool(p.get('fresh',False)))

def unified_status035(p):return UNIFIED035.get()

class H(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def allowed_origin(self):
        origin=self.headers.get('Origin','')
        allowed=os.environ.get('PAGES_ORIGIN','').strip().rstrip('/')
        return origin if allowed.startswith('https://') and origin==allowed else ''
    def do_OPTIONS(self):
        if self.path not in ROUTES or not self.allowed_origin():
            self.send(403,{'error':'Origin not allowed'});return
        self.send_response(204);self.send_header('Access-Control-Allow-Origin',self.allowed_origin());self.send_header('Vary','Origin');self.send_header('Access-Control-Allow-Methods','POST, OPTIONS');self.send_header('Access-Control-Allow-Headers','Content-Type, Authorization');self.send_header('Access-Control-Max-Age','600');self.send_header('Content-Length','0');self.end_headers()
    def send(self,code,data,ctype='application/json'):
        if not isinstance(data,bytes):data=json.dumps(data,allow_nan=False,default=str,ensure_ascii=False).encode()
        self.send_response(code);
        if self.allowed_origin():self.send_header('Access-Control-Allow-Origin',self.allowed_origin());self.send_header('Vary','Origin')
        self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store' if ctype=='application/json' else 'no-cache');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.end_headers();self.wfile.write(data)
    def do_GET(self):
        f={'/':'index.html','/index.html':'index.html','/manifest.webmanifest':'manifest.webmanifest','/sw.js':'sw.js','/icon.png':'icon.png','/icon512.png':'icon512.png'}.get(urlparse(self.path).path)
        if not f:self.send(404,{'error':'Not found'});return
        ct={'html':'text/html; charset=utf-8','webmanifest':'application/manifest+json','js':'application/javascript','png':'image/png'}[f.rsplit('.',1)[1]];self.send(200,(ROOT/f).read_bytes(),ct)
    def do_POST(self):
        origin=self.headers.get('Origin','')
        if origin and not self.allowed_origin() and origin!='https://'+self.headers.get('Host',''):
            self.send(403,{'error':'Origin not allowed'});return
        token=os.environ.get('APP_ACCESS_TOKEN','');auth=self.headers.get('Authorization','');
        if len(token)<24 or not hmac.compare_digest(auth,'Bearer '+token):self.send(401,{'error':'ต้องตั้ง APP_ACCESS_TOKEN ≥24 ตัวอักษร และกรอกในหน้า ตั้งค่า'});return
        if self.path not in ROUTES:self.send(404,{'error':'Not found'});return
        if not lock.acquire(False):self.send(429,{'error':'Gateway busy — รอคำขออื่นเสร็จก่อน'});return
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=100000:raise ValueError('Invalid body size')
            p=json.loads(self.rfile.read(n)); fn={'/api/scan':scan,'/api/inspect':inspect,'/api/test':lambda p:test_connection(),'/api/hunter/start':lambda p:hunter_start(),'/api/hunter/batch':hunter_batch,'/api/score':score_candidate,'/api/hybrid/start':lambda p:hybrid_start034(),'/api/hybrid/batch':hybrid_batch034,'/api/smart/start':lambda p:smart_start034(),'/api/smart/batch':smart_batch034,'/api/smart/score':smart_score034,'/api/unified/start':unified_start035,'/api/unified/status':unified_status035}[self.path];self.send(200,fn(p))
        except (ValueError,KeyError,TypeError) as e:self.send(400,{'error':str(e)[:200]})
        except Exception as e:self.send(502,{'error':type(e).__name__+' — ตรวจสอบสิทธิ์ข้อมูล/เครือข่าย'})
        finally:lock.release()
if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8080'))),H).serve_forever()
