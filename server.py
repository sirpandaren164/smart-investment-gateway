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
        z=replay.replay(fs,rows,obs); z.update(source='Yahoo 1m | intentional lag ≥20min | historical watch only',live=False)
    elif mode in ('IEX','SIP'):
        c=m.context(); fs=alpaca(allsyms,c,mode.lower());z=replay.replay(fs,rows,c['now']);age=(m.utc()-c['cutoff']).total_seconds();live=mode=='SIP' and 0<=age<=120 and m.utc()<c['close'] and z['coverage_ok']
        if mode=='SIP' and not live:z['rows']=[];z['early_rows']=[]
        z.update(source='Alpaca '+mode+(' | IEX partial-market watch only' if mode=='IEX' else ' | consolidated, entitlement required'),live=live,age=age)
    else:raise ValueError('Unknown mode')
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

class H(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def allowed_origin(self):
        origin=self.headers.get('Origin','')
        allowed=os.environ.get('PAGES_ORIGIN','').strip().rstrip('/')
        return origin if allowed.startswith('https://') and origin==allowed else ''
    def do_OPTIONS(self):
        if self.path not in ('/api/scan','/api/inspect') or not self.allowed_origin():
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
        if self.path not in ('/api/scan','/api/inspect'):self.send(404,{'error':'Not found'});return
        if not lock.acquire(False):self.send(429,{'error':'กำลังประมวลผลคำขออื่น'});return
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=100000:raise ValueError('Invalid body size')
            p=json.loads(self.rfile.read(n)); result=scan(p) if self.path=='/api/scan' else inspect(p);self.send(200,result)
        except (ValueError,KeyError,TypeError) as e:self.send(400,{'error':str(e)[:200]})
        except Exception as e:self.send(502,{'error':type(e).__name__+' — ตรวจสอบสิทธิ์ข้อมูล/เครือข่าย'})
        finally:lock.release()
if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8080'))),H).serve_forever()
