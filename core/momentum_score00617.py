"""M17-v1 decision support. No orders, no trading-engine imports. Indicative current fundamentals only."""
import math,time,json,sys
from datetime import datetime,timezone
RULE='M17-v1'; TTL=6*3600; QUARTER_MAX=180*86400
FIELDS=('symbol','quoteType','currency','financialCurrency','sector','mostRecentQuarter','trailingEps','revenueGrowth','operatingMargins','returnOnEquity','debtToEquity','freeCashflow','sharesOutstanding','earningsTimestampStart','earningsTimestampEnd')
WEIGHTS={'momentum':25,'fundamental':30,'valuation':15,'entry':20,'liquidity':10}
def num(x):
    try:
        if isinstance(x,bool):return None
        x=float(x);return x if math.isfinite(x) else None
    except (TypeError,ValueError,OverflowError):return None
def clip(x):return max(0.,min(1.,x))
def ramp(x,a,b):return clip((x-a)/(b-a))
def valid_record(rec,now):
    t=num(rec.get('fetched')) if isinstance(rec,dict) else None
    return t is not None and 0<=now-t<=TTL

def get_fundamentals(symbol):
    import yfinance as yf
    ticker=symbol.replace('.','-');info=yf.Ticker(ticker).get_info()
    if not isinstance(info,dict) or str(info.get('symbol','')).upper()!=ticker.upper():raise ValueError('symbol mismatch / missing data')
    return {'fetched':time.time(),'source':'Yahoo Finance / yfinance','data':{k:(info.get(k) if isinstance(info.get(k),(str,int,float)) and (not isinstance(info.get(k),float) or math.isfinite(info.get(k))) else None) for k in FIELDS}}

def evaluate(row,rec=None,view='Momentum',now=None):
    now=time.time() if now is None else now;price=float(row['price']);dist=100*(price/float(row['vwap'])-1);rv=float(row['rvol']);m5=float(row['m5']);day=float(row['day_pct']);m30=float(row['m30']);dollar=float(row['dollar']);extended=row['risk'].startswith('EXTENDED') or day>=8 or m30>=3 or dist>=3
    parts={'momentum':25*clip(float(row['early_score'] if view=='Early Breakout' else row['score'])/100),'entry':20*(.6*(1-ramp(dist,.5,3))+.4*ramp(m5,0,.5)),'liquidity':10*(.6*ramp(rv,1.2,3)+.4*ramp(math.log10(max(1,dollar)),6,8)),'fundamental':None,'valuation':None}
    notes=[];metrics={};event='EARNINGS UNKNOWN';weak=False
    if not valid_record(rec,now):notes.append('Fundamentals missing / expired')
    else:
        d=rec.get('data',{});q=num(d.get('mostRecentQuarter'));sector=str(d.get('sector') or '').lower()
        if str(d.get('symbol') or '').upper()!=row['symbol'].replace('.','-').upper():notes.append('Symbol mismatch')
        elif d.get('quoteType')!='EQUITY' or d.get('currency')!='USD' or d.get('financialCurrency')!='USD':notes.append('Unsupported instrument / currency')
        elif not sector or 'financial' in sector or 'real estate' in sector:notes.append('Sector model not calibrated (financials / REITs)')
        elif q is None or not 0<=now-q<=QUARTER_MAX:notes.append('Quarter date missing / older than 180d')
        else:
            keys=('trailingEps','revenueGrowth','operatingMargins','returnOnEquity','debtToEquity','freeCashflow','sharesOutstanding');v={k:num(d.get(k)) for k in keys};metrics.update(v);metrics['quarter']=datetime.fromtimestamp(q,timezone.utc).strftime('%Y-%m-%d')
            eps,growth,margin,roe,de,fcf,shares=(v[k] for k in keys)
            if all(x is not None for x in (eps,growth,margin,roe,de,fcf)) and de>=0:
                parts['fundamental']=6*(eps>0)+6*ramp(growth,-.10,.20)+6*ramp(margin,0,.25)+5*ramp(roe,0,.25)+4*(1-ramp(de,30,200))+3*(fcf>0)
                weak=eps<=0 or fcf<=0 or margin<=0
            else:notes.append('Missing / invalid quality metric')
            if eps is not None and fcf is not None and shares is not None and shares>0 and price>0:
                ey=eps/price;fy=fcf/(shares*price);metrics.update(pe=(price/eps if eps>0 else None),fcf_yield=fy)
                parts['valuation']=8*ramp(ey,0,.07)+7*ramp(fy,0,.06)
            else:notes.append('Missing EPS / FCF / shares')
        e1=num(d.get('earningsTimestampStart'));e2=num(d.get('earningsTimestampEnd'))
        if e1 is not None and e2 is not None and e1<=e2 and e2>=now-86400:
            event='EARNINGS NEAR' if e1<=now+3*86400 else 'Earnings date estimated / outside 3d'
    total=sum(parts.values()) if all(x is not None for x in parts.values()) else None
    label='NO CHASE' if extended else ('INSUFFICIENT DATA' if total is None else ('RISK REVIEW' if weak or event=='EARNINGS NEAR' else ('PRIORITY REVIEW' if total>=75 else 'WATCH' if total>=60 else 'LOW PRIORITY')))
    return {'rule':RULE,'total':total,'parts':parts,'label':label,'notes':notes,'metrics':metrics,'event':event,'dist':dist,'source':rec.get('source') if valid_record(rec,now) else None,'fetched':rec.get('fetched') if valid_record(rec,now) else None}
if __name__=='__main__':
    try:print(json.dumps(get_fundamentals(sys.argv[1]),allow_nan=False),flush=True)
    except Exception as e:print(json.dumps({'error':type(e).__name__}),flush=True)
