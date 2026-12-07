"""Expanded EOD research scanner. Not a trade engine or fundamental certification."""
import csv,io,json,math,urllib.request,datetime as dt
from pathlib import Path
from portfolio006 import metrics,SYMBOL
P=Path(__file__).resolve().parent
URL='https://datahub.io/core/s-and-p-500-companies/_r/-/data/constituents.csv'
SOURCE='DataHub / Wikipedia S&P 500 constituents, CC BY-SA 4.0; not official index feed'
CACHE=P/'hunter_cache'

def write(path,data):
 path.parent.mkdir(exist_ok=True,parents=True);tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False),encoding='utf-8');tmp.replace(path)

def parse_csv(text):
 rows=list(csv.DictReader(io.StringIO(text.lstrip('\ufeff'))));out={}
 for r in sorted(rows,key=lambda x:x.get('Symbol','')):
  s=r.get('Symbol','').strip().upper();cik=r.get('CIK','').strip().lstrip('0');sector=r.get('GICS Sector','').strip()
  if not SYMBOL.fullmatch(s) or not cik.isdigit() or not sector:raise ValueError('Unexpected constituent schema')
  # One listed security per issuer, alphabetical share-class tie-break.
  out.setdefault(cik,dict(symbol=s,sector=sector,name=r.get('Security','')))
 if not 490<=len(out)<=510:raise ValueError('Unexpected issuer count')
 return sorted(out.values(),key=lambda r:r['symbol'])

def universe(fetch=None):
 f=CACHE/'universe.json';today=dt.datetime.now(dt.timezone.utc).date().isoformat()
 if f.exists():
  z=json.loads(f.read_text(encoding='utf-8'))
  if z['retrieved']==today:return z
 try:
  if fetch is None:
   req=urllib.request.Request(URL,headers={'User-Agent':'SmartInvestmentBot/006.3'} )
   with urllib.request.urlopen(req,timeout=20) as r: raw=r.read(1000000).decode('utf-8-sig')
  else:raw=fetch()
  z=dict(retrieved=today,source=SOURCE,rows=parse_csv(raw));write(f,z);return z
 except Exception:
  # Do not silently use old membership as current.
  raise ValueError('Universe download failed; retry')

def select(rows,n):
 if n not in (100,250,500):raise ValueError('Invalid scope')
 # Sector round-robin, deterministic, not largest market-cap ranking.
 groups={}
 for r in sorted(rows,key=lambda r:r['symbol']):groups.setdefault(r['sector'],[]).append(r)
 out=[]
 while len(out)<min(n,len(rows)):
  for k in sorted(groups):
   if groups[k] and len(out)<n:out.append(groups[k].pop(0))
 return out

def vendor_symbol(s):return s.replace('.','-')
def batch(names,end,download=None):
 if not names:return {},{}
 if download is None:
  import yfinance as yf
  download=yf.download
 aliases={vendor_symbol(s):s for s in names};out={};err={}
 try:
  frame=download(list(aliases),period='18mo',interval='1d',auto_adjust=False,group_by='ticker',threads=4,progress=False,timeout=15)
 except Exception as e:return {},{s:type(e).__name__ for s in names}
 for alias,s in aliases.items():
  try:
   h=frame[alias] if getattr(frame.columns,'nlevels',1)>1 else frame if len(names)==1 else None
   if h is None:raise ValueError('missing ticker')
   m=metrics(h,end)
   from levels00610 import history
   try:m['levels610']=history(h,end)
   except Exception as e:m['levels610']=dict(version=1,date=str(end),error=type(e).__name__)
   out[s]=m
  except Exception as e:err[s]=str(e)[:80] or type(e).__name__
 return out,err

def rank(rows,stats,reviewed=()):
 out=[];reviewed=set(reviewed)
 for r in rows:
  s=r['symbol'];m=stats.get(s)
  if not m:continue
  # Technical candidate score, not quality/fair value. Prefer rising long-term trend, pullback, lower vol.
  if m['flag']=='WEAK / REVIEW':continue
  score=(.5 if m['flag']=='WATCH / PULLBACK' else 0)+.3*max(-1,min(1,m['r63']/.20))+.2*max(0,1-m['vol']/.60)
  out.append(dict(**r,**m,score=score,review='REVIEW RECORD / RECHECK' if s in reviewed else 'UNREVIEWED / WATCH ONLY'))
 return sorted(out,key=lambda r:(-r['score'],r['symbol']))
