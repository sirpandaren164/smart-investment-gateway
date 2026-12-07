"""Mobile gateway. Read-only data, private access token, no order route."""
import os,sys,json,time,hmac,threading,re,math
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlparse
sys.path.insert(0,str(Path(__file__).parent/'core'))
import momentum00616 as m
import institutional00618 as inst
import data00620 as replay
import pandas as pd
ROOT=Path(__file__).parent/'static'; lock=threading.Lock()
KEY=os.environ.get('ALPACA_KEY','');SECRET=os.environ.get('ALPACA_SECRET','')
def alpaca(symbols,c,feed):
    if not KEY or not SECRET: raise ValueError('ตั้ง ALPACA_KEY / ALPACA_SECRET ใน Cloud ก่อน')
    params=dict(symbols=','.join(symbols),timeframe='1Min',start=c['prior'][-1][0].isoformat(),end=(c['cutoff']-m.STEP).isoformat(),limit=10000,adjustment='raw',feed=feed,sort='asc');out={};seen=set()
    for _ in range(30):
        d=replay.request(params,{'APCA-API-KEY-ID':KEY,'APCA-API-SECRET-KEY':SECRET})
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
    raw=inst.get_sec(symbol,agent);a=inst.annual_facts(raw,cut.tz_convert('America/New_York').date());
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

def data_call(params):
    global LAST_DATA_CALL
    if not KEY or not SECRET:raise ValueError('ตั้ง ALPACA_KEY / ALPACA_SECRET ใน Render ก่อน')
    time.sleep(max(0,.4-(time.monotonic()-LAST_DATA_CALL)));LAST_DATA_CALL=time.monotonic()
    return replay.request(params,{'APCA-API-KEY-ID':KEY,'APCA-API-SECRET-KEY':SECRET})

def constituents():
    global UNIVERSE_CACHE
    if UNIVERSE_CACHE and time.time()-UNIVERSE_CACHE[0]<21600:return UNIVERSE_CACHE[1]
    req=urllib.request.Request(hunter.URL,headers={'User-Agent':'SmartInvestmentMobile/003'})
    with urllib.request.urlopen(req,timeout=15) as response:
        rows=hunter.parse_csv(response.read(1000000).decode('utf-8-sig'))
    UNIVERSE_CACHE=(time.time(),rows);return rows

def test_connection():
    out={'build':'003','render':True,'token':True,'alpaca':False,'sec_config':False,'market':'UNKNOWN'}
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

def sip_frames(symbols,c):
    # Only request regular hours. Prior sessions include close for previous-day return.
    out={}; windows=[(op,min(cl,op+(c['cutoff']-c['open']))) for op,cl in c['prior']]
    windows[0]=(c['prior'][0][0],c['prior'][0][1]);windows.append((c['open'],c['cutoff']))
    for op,end in windows:
        params=dict(symbols=','.join(symbols),timeframe='1Min',start=op.isoformat(),end=(end-m.STEP).isoformat(),limit=10000,adjustment='raw',feed='sip',sort='asc');seen=set()
        for _ in range(10):
            j=data_call(params)
            for s,rows in j.get('bars',{}).items():
                if s not in symbols:raise ValueError('Unexpected symbol mapping')
                out.setdefault(s,[]).extend([[b['t'],b['o'],b['h'],b['l'],b['c'],b['v']] for b in rows])
            t=j.get('next_page_token')
            if not t:break
            if t in seen:raise ValueError('Repeated pagination token')
            seen.add(t);params['page_token']=t
        else:raise ValueError('Pagination limit')
    fs={}
    for s,rows in out.items():
        try:fs[s]=m.frame(rows)
        except ValueError:pass
    return fs

def hunter_start():
    rows=constituents();obs=replay.reference();c=m.context(obs)
    return dict(build='003',symbols=rows,observed=str(c['now']),cutoff=str(c['cutoff']),source=hunter.SOURCE,mode='DELAYED_SIP')

def hunter_batch(p):
    obs=m.utc(p['observed']);now=m.utc()
    if obs>replay.reference(now) or now-obs>pd.Timedelta(days=7):raise ValueError('Snapshot outside historical window')
    c=m.context(obs);allrows={r['symbol']:r for r in constituents()};syms=p['symbols']
    if not isinstance(syms,list) or not 1<=len(syms)<=25 or len(set(syms))!=len(syms) or any(s not in allrows for s in syms):raise ValueError('Invalid batch')
    fs=sip_frames(list(dict.fromkeys(syms+(inst.BENCH if p.get('benchmark') is True else []))),c)
    z=classify(fs,[allrows[s] for s in syms],c)
    if p.get('benchmark') is True:z['market']=inst.market_context(fs,c)
    z.update(source='Alpaca SIP historical ≥20min | WATCH ONLY',live=False,mode='DELAYED_SIP',symbols=syms)
    return z

@lru_cache(maxsize=128)
def cached_annual(symbol,day,bucket):
    raw=inst.get_sec(symbol,os.environ.get('SEC_USER_AGENT',''))
    return inst.annual_facts(raw,day)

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
    a=cached_annual(s,str(cut.tz_convert('America/New_York').date()),int(time.time()//21600))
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
        if not lock.acquire(False):self.send(429,{'error':'กำลังประมวลผลคำขออื่น'});return
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=100000:raise ValueError('Invalid body size')
            p=json.loads(self.rfile.read(n)); fn={'/api/scan':scan,'/api/inspect':inspect,'/api/test':lambda p:test_connection(),'/api/hunter/start':lambda p:hunter_start(),'/api/hunter/batch':hunter_batch,'/api/score':score_candidate}[self.path];self.send(200,fn(p))
        except (ValueError,KeyError,TypeError) as e:self.send(400,{'error':str(e)[:200]})
        except Exception as e:self.send(502,{'error':type(e).__name__+' — ตรวจสอบสิทธิ์ข้อมูล/เครือข่าย'})
        finally:lock.release()
if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8080'))),H).serve_forever()
