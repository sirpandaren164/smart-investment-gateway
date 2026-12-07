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
ROUTES=('/api/scan','/api/inspect','/api/test','/api/hunter/start','/api/hunter/batch','/api/score')
UNIVERSE_CACHE=None
LAST_DATA_CALL=0.0
DATA_LOCK=threading.Lock(); UNIVERSE_LOCK=threading.Lock(); SEC_LOCK=threading.RLock(); LAST_SEC=0.0
BUILD_REV='003.2'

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
        req=urllib.request.Request(hunter.URL,headers={'User-Agent':'SmartInvestmentMobile/003.2'})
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
            q=m.measure(fs[s],c);valid+=1
            if q:qualified.append(dict(q,**r))
            else:
                q=near_measure(fs[s],c)
                if q:near.append(dict(q,**r))
        except (ValueError,KeyError) as e:errors[s]=str(e)[:100]
    top,early=m.rankings(qualified)
    # Keep partial lists for batch merging; final client enforces global coverage.
    return dict(observed=str(c['now']),cutoff=str(c['cutoff']),total=len(rows),valid=valid,qualified=len(qualified),early_count=len([r for r in qualified if r['early']]),rows=top,early_rows=early,near_rows=sorted(near,key=lambda r:(-r['score'],r['symbol']))[:10],near_count=len(near),errors=errors,coverage_ok=bool(rows) and valid/len(rows)>=.9)

def sip_frames(symbols,c,fresh=False,stats=None):
    out={}; windows=[(op,min(cl,op+(c['cutoff']-c['open']))) for op,cl in c['prior']]
    windows[0]=(c['prior'][0][0],c['prior'][0][1]);windows.append((c['open'],c['cutoff']))
    if stats is None:stats={}
    stats.update(prior_hits=0,provider_pages=0)
    for i,(op,end) in enumerate(windows):
        # Only reuse exact historical window and exact symbols/feed/adjustment.
        key=('sip','raw',tuple(sorted(symbols)),str(op),str(end)); prior=i<len(windows)-1
        chunk=PRIOR_CACHE.get(key) if prior and not fresh else None
        if chunk is not None:stats['prior_hits']+=1
        else:
            chunk={};params=dict(symbols=','.join(symbols),timeframe='1Min',start=op.isoformat(),end=(end-m.STEP).isoformat(),limit=10000,adjustment='raw',feed='sip',sort='asc');seen=set()
            for _ in range(10):
                stats['provider_pages']+=1;j=data_call(params)
                for symbol,rows in j.get('bars',{}).items():
                    if symbol not in symbols:raise ValueError('Unexpected symbol mapping')
                    chunk.setdefault(symbol,[]).extend([[b['t'],b['o'],b['h'],b['l'],b['c'],b['v']] for b in rows])
                t=j.get('next_page_token')
                if not t:break
                if t in seen:raise ValueError('Repeated pagination token')
                seen.add(t);params['page_token']=t
            else:raise ValueError('Pagination limit')
            # Missing symbols or duplicate/off-grid/invalid bars still handled by exact() below.
            # Cache only complete-length prior windows; never cache incomplete provider responses.
            if prior and all(len(chunk.get(symbol,[]))==int((end-op)/m.STEP) for symbol in symbols):PRIOR_CACHE.put(key,chunk)
        for symbol,rows in chunk.items():out.setdefault(symbol,[]).extend(rows)
    fs={}
    for symbol,rows in out.items():
        try:fs[symbol]=m.frame(rows)
        except ValueError:pass
    return fs

def hunter_start():
    rows=constituents();obs=replay.reference();c=m.context(obs)
    return dict(build='003',revision=BUILD_REV,symbols=rows,observed=str(c['now']),cutoff=str(c['cutoff']),source=hunter.SOURCE,mode='DELAYED_SIP')

def hunter_batch(p):
    obs=m.utc(p['observed']);now=m.utc()
    if obs>replay.reference(now) or now-obs>pd.Timedelta(days=7):raise ValueError('Snapshot outside historical window')
    c=m.context(obs);allrows={r['symbol']:r for r in constituents()};syms=p['symbols']
    if not isinstance(syms,list) or not 1<=len(syms)<=25 or len(set(syms))!=len(syms) or any(s not in allrows for s in syms):raise ValueError('Invalid batch')
    bench=p.get('benchmark') is True;fresh=p.get('fresh') is True
    key=(str(c['cutoff']),tuple((s,allrows[s].get('sector','')) for s in syms),bench)
    z=BATCH_CACHE.get(key) if not fresh else None
    if z is not None:
        z['observed']=str(c['now']);z['speed']={'batch_hit':1,'prior_hits':0,'provider_pages':0};return z
    stats={};fs=sip_frames(list(dict.fromkeys(syms+(inst.BENCH if bench else []))),c,fresh=fresh,stats=stats)
    z=classify(fs,[allrows[s] for s in syms],c)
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
            p=json.loads(self.rfile.read(n)); fn={'/api/scan':scan,'/api/inspect':inspect,'/api/test':lambda p:test_connection(),'/api/hunter/start':lambda p:hunter_start(),'/api/hunter/batch':hunter_batch,'/api/score':score_candidate}[self.path];self.send(200,fn(p))
        except (ValueError,KeyError,TypeError) as e:self.send(400,{'error':str(e)[:200]})
        except Exception as e:self.send(502,{'error':type(e).__name__+' — ตรวจสอบสิทธิ์ข้อมูล/เครือข่าย'})
        finally:lock.release()
if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8080'))),H).serve_forever()
