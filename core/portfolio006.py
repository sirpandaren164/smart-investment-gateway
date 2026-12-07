"""006 portfolio review: all returned positions; EOD indicators are not fundamental certification."""
import re, math
from account_dashboard import rows,unwrap,val,amount
from decimal import Decimal
from datetime import datetime,timezone
SYMBOL=re.compile(r'[A-Z][A-Z0-9.\-]{0,14}\Z')
def symbols(result,extra=''):
 p,status=rows(result.get('positions'),('data','positions','items','list','holdings'))
 names={str(val(x,'symbol','ticker')) for x in p if val(x,'currency')=='USD'}
 names.update(x.strip().upper() for x in re.split(r'[,\s]+',extra) if x.strip())
 if any(not SYMBOL.fullmatch(x) for x in names):raise ValueError('Invalid symbol; use US tickers separated by commas')
 if len(names)>100:raise ValueError('Maximum 100 US tickers per scan')
 return sorted(names)
def metrics(h,end):
 import pandas as pd
 h=h.copy(); h=h[[x.date()<=end for x in h.index]].sort_index(); h=h[~h.index.duplicated(keep='last')]; c=h['Close'].dropna(); adj=h['Adj Close'].dropna()
 if len(c)<201 or len(adj)<201 or c.index[-1].date()!=end or adj.index[-1].date()!=end:raise ValueError('Missing current EOD or 201 sessions')
 if not (c>0).all() or not (adj>0).all():raise ValueError('Non-positive prices')
 price=float(c.iloc[-1]);a=float(adj.iloc[-1]);s50=float(adj.tail(50).mean());s200=float(adj.tail(200).mean());r20=float(a/adj.iloc[-21]-1);r63=float(a/adj.iloc[-64]-1);vol=float(adj.pct_change().tail(60).std()*math.sqrt(252));dd=float(a/adj.tail(252).max()-1)
 if not all(math.isfinite(x) for x in (price,s50,s200,r20,r63,vol,dd)):raise ValueError('Nonfinite metrics')
 # Adjusted trend and raw close are separate price bases. No trade triggers.
 flag='WEAK / REVIEW' if a<s200 else 'WATCH / PULLBACK' if a<s50 else 'HOLD / TREND'
 return dict(price=price,date=str(end),r20=r20,r63=r63,vol=vol,dd=dd,flag=flag,adjusted_basis='Yahoo adjusted daily')
def fetch_metrics(names,progress=lambda x:None):
 import yfinance as yf
 from live_engine import latest_session
 end=latest_session().date();out={};errors={}
 for s in names:
  try:
   h=yf.Ticker(s).history(period='18mo',auto_adjust=False,timeout=12);out[s]=metrics(h,end)
  except Exception as e:errors[s]=type(e).__name__
  progress(f'Portfolio EOD {len(out)+len(errors)}/{len(names)}: {s}')
 return out,errors

def review(result,stats,extra=''):
 p,state=rows(result.get('positions'),('data','positions','items','list','holdings')); out=[]; seen=set(); eligible=[]
 for r in p:
  t=str(val(r,'symbol','ticker'));ccy=str(val(r,'currency'));q=amount(val(r,'quantity','position_quantity'));mv=amount(val(r,'market_value','position_market_value'));cost=amount(val(r,'cost_price','average_cost','avg_cost'));m=stats.get(t) if ccy=='USD' else None
  est=q*Decimal(str(m['price'])) if m and q is not None and q>=0 else None
  out.append(dict(symbol=t,ccy=ccy,qty=q,cost=cost,broker=mv,estimate=est,metrics=m,flag=m['flag'] if m else 'NO EOD / REVIEW',held=True));seen.add(t)
 for t in symbols(result,extra):
  if t not in seen:out.append(dict(symbol=t,ccy='USD',qty=None,cost=None,broker=None,estimate=None,metrics=stats.get(t),flag=stats[t]['flag'] if t in stats else 'NO EOD / REVIEW',held=False))
 # Only weight the fully valued USD sleeve, not entire multi-currency account.
 held=[r for r in out if r['held'] and r['ccy']=='USD'];complete=state=='OK' and len({r['symbol'] for r in held})==len(held) and all(r['estimate'] is not None for r in held);total=sum((r['estimate'] for r in held),Decimal(0)) if complete else None
 for r in out:r['weight']=float(r['estimate']/total) if total and r['estimate'] is not None else None
 ranked=sorted((r for r in out if r['metrics'] and r['metrics']['vol']>0),key=lambda r:(-r['metrics']['r63']/r['metrics']['vol'],r['symbol']))
 for i,r in enumerate(ranked,1):r['rank']=i
 return out,complete
