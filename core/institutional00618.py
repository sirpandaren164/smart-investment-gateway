"""M18-v1 research only. SEC annual as-filed facts; market/sector price proxies; news associations, never causal attribution."""
import os,sys,json,time,math,urllib.request,urllib.parse,re
from pathlib import Path
from datetime import date,timedelta
from momentum00616 import utc,exact,STEP,context,Provider
from momentum_score00617 import ramp,clip
RULE='M18-v1'
SECTORS={'Technology':'XLK','Information Technology':'XLK','Financials':'XLF','Financial Services':'XLF','Health Care':'XLV','Healthcare':'XLV','Consumer Discretionary':'XLY','Consumer Cyclical':'XLY','Consumer Staples':'XLP','Consumer Defensive':'XLP','Energy':'XLE','Industrials':'XLI','Materials':'XLB','Basic Materials':'XLB','Communication Services':'XLC','Utilities':'XLU','Real Estate':'XLRE'}
BENCH=['SPY']+sorted(set(SECTORS.values()))
def market_stat(f,c):
    z=exact(f,c['open'],c['cutoff']);prev=exact(f,c['prior'][0][1]-STEP,c['prior'][0][1]).Close.iloc[-1];p=float(z.Close.iloc[-1]);vol=float(z.Volume.sum())
    if vol<=0 or len(z)<31:raise ValueError('Insufficient benchmark')
    vwap=float((((z.High+z.Low+z.Close)/3)*z.Volume).sum()/vol)
    return dict(day=100*(p/prev-1),m30=100*(p/z.Close.iloc[-31]-1),vwap_dist=100*(p/vwap-1))
def market_context(frames,c):
    stats={}
    for s in BENCH:
        try:stats[s]=market_stat(frames[s],c)
        except (ValueError,KeyError):pass
    spy=stats.get('SPY');sectors=[]
    if spy:
        sectors=sorted([dict(symbol=s,day=x['day'],relative=x['day']-spy['day'],rs30=x['m30']-spy['m30']) for s,x in stats.items() if s!='SPY'],key=lambda x:(-x['relative'],x['symbol']))
    regime='UNKNOWN'
    if spy and len(sectors)>=10:
        breadth=sum(x['day']>0 for x in sectors)/len(sectors)
        regime='RISK ON' if spy['day']>.25 and spy['vwap_dist']>0 and breadth>=.6 else 'RISK OFF' if spy['day']<-.25 and spy['vwap_dist']<0 and breadth<=.4 else 'MIXED'
    return dict(cutoff=str(c['cutoff']),regime=regime,spy=spy,sectors=sectors,coverage=len(sectors),note='Intraday SPY/sector ETF price proxies; not capital flow')
def relative(row,market):
    if not market.get('spy'):return None
    spy=market['spy'];sector=SECTORS.get(row.get('sector'));sec=next((x for x in market['sectors'] if x['symbol']==sector),None)
    return dict(rs_day=row['day_pct']-spy['day'],rs30=row['m30']-spy['m30'],sector=sector,sector_rank=next((i for i,x in enumerate(market['sectors'],1) if x['symbol']==sector),None),vs_sector=row['day_pct']-sec['day'] if sec else None)

def request_json(url,headers):
    with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=15) as r:return json.load(r)
def sec_headers(agent):
    if not isinstance(agent,str) or not re.search(r'[^\s@]+@[^\s@]+\.[^\s@]+',agent):raise ValueError('SEC User-Agent requires organization and contact email')
    return {'User-Agent':agent,'Accept':'application/json'}
def get_sec(symbol,agent):
    h=sec_headers(agent);mapping=request_json('https://www.sec.gov/files/company_tickers.json',h);s=symbol.replace('.','-').upper();matches=[x for x in mapping.values() if str(x['ticker']).upper()==s]
    if len(matches)!=1:raise ValueError('SEC ticker mapping missing/ambiguous')
    cik=str(matches[0]['cik_str']).zfill(10);time.sleep(.25);obj=request_json('https://data.sec.gov/api/xbrl/companyfacts/CIK'+cik+'.json',h)
    if str(obj.get('cik')).zfill(10)!=cik:raise ValueError('CIK mismatch')
    return obj

def annual_facts(obj,asof):
    """Only annual 10-K/10-K-A facts in USD; select one common accession; previous day filed cutoff.
    No point-in-time claim for current ticker mapping. Historical callers must supply reviewed CIK mapping.
    """
    d=date.fromisoformat(str(asof)[:10]);g=obj.get('facts',{}).get('us-gaap',{})
    def entries(tags,unit='USD',duration=True):
        for tag in tags:
            for r in g.get(tag,{}).get('units',{}).get(unit,[]):
                try:
                    en=date.fromisoformat(r['end']);fi=date.fromisoformat(r['filed']);val=float(r['val']);ac=r['accn']
                    if r['form'] not in ('10-K','10-K/A') or not en<=fi<d or not math.isfinite(val):continue
                    if duration and not 330<=(en-date.fromisoformat(r['start'])).days<=400:continue
                    if not duration and r.get('start'):continue
                    yield dict(r,val=val,tag=tag)
                except (KeyError,ValueError,TypeError):continue
    rev=list(entries(('RevenueFromContractWithCustomerExcludingAssessedTax','Revenues','SalesRevenueNet')))
    if not rev:return None
    anchor=max(rev,key=lambda r:(r['end'],r['filed'],r['accn']));end=anchor['end'];acc=anchor['accn'];filed=anchor['filed']
    if (d-date.fromisoformat(end)).days>550:return None
    provenance={}
    def find(name,tags,unit='USD',duration=True,target=end):
        # Prefer tag order, reject conflicting duplicates of same tag/period/accession.
        for tag in tags:
            rr=[r for r in entries((tag,),unit,duration) if r['accn']==acc and r['end']==target]
            if rr:
                if len(set(r['val'] for r in rr))!=1:return None
                provenance[name]=dict(tag=tag,end=target,accn=acc,filed=rr[0]['filed']);return rr[0]['val']
        return None
    revtags=('RevenueFromContractWithCustomerExcludingAssessedTax','Revenues','SalesRevenueNet')
    rev0=find('revenue',revtags);prevends=sorted({r['end'] for r in rev if r['accn']==acc and 330<=(date.fromisoformat(end)-date.fromisoformat(r['end'])).days<=400},reverse=True)
    rev1=find('prior_revenue',revtags,target=prevends[0]) if prevends else None
    op=find('operating_income',('OperatingIncomeLoss',));ni=find('net_income',('NetIncomeLoss','ProfitLoss'));cfo=find('cash_operating',('NetCashProvidedByUsedInOperatingActivities',));capex=find('capex',('PaymentsToAcquirePropertyPlantAndEquipment',));eq=find('equity',('StockholdersEquity',),duration=False);liab=find('liabilities',('Liabilities',),duration=False)
    eps=find('eps',('EarningsPerShareDiluted',),'USD/shares');shares=find('weighted_shares',('WeightedAverageNumberOfDilutedSharesOutstanding',),'shares')
    if any(x is None for x in (rev0,rev1,op,ni,cfo,capex,eq,liab,eps,shares)) or min(rev0,rev1,eq,shares)<=0 or capex<0 or liab<0:return None
    return dict(cik=str(obj.get('cik','')),period=end,filed=filed,accession=acc,entity=obj.get('entityName',''),growth=rev0/rev1-1,margin=op/rev0,roe=ni/eq,leverage=liab/eq,fcf=cfo-capex,eps=eps,shares=shares,provenance=provenance)
def score(row,annual,view='Momentum'):
    # Conservative research model; not directly equivalent to Yahoo M17. Annual weighted shares proxy.
    if not annual or row.get('sector') in ('Financials','Financial Services','Real Estate'):return None
    a=annual;p=float(row['price']);q=6*(a['eps']>0)+6*ramp(a['growth'],-.10,.20)+6*ramp(a['margin'],0,.25)+5*ramp(a['roe'],0,.25)+4*(1-ramp(a['leverage'],.5,3))+3*(a['fcf']>0)
    v=8*ramp(a['eps']/p,0,.07)+7*ramp(a['fcf']/(a['shares']*p),0,.06)
    dist=100*(p/float(row['vwap'])-1);entry=20*(.6*(1-ramp(dist,.5,3))+.4*ramp(row['m5'],0,.5));liq=10*(.6*ramp(row['rvol'],1.2,3)+.4*ramp(math.log10(max(1,row['dollar'])),6,8));mom=25*clip(row['early_score' if view=='Early Breakout' else 'score']/100)
    total=q+v+entry+liq+mom;weak=min(a['eps'],a['fcf'],a['margin'])<=0
    return dict(total=total,fund=q,val=v,technical=entry+liq+mom,label='NO CHASE' if row['risk'].startswith('EXTENDED') else 'RISK REVIEW' if weak else 'PRIORITY REVIEW' if total>=75 else 'WATCH' if total>=60 else 'LOW PRIORITY')
def news(symbol,cutoff,key,secret):
    t=utc(cutoff);start=t-timedelta(days=2);params=dict(symbols=symbol,start=start.isoformat(),end=t.isoformat(),limit=20,sort='desc',include_content='false')
    if not key or not secret:raise ValueError('Alpaca news credentials unavailable')
    data=request_json('https://data.alpaca.markets/v1beta1/news?'+urllib.parse.urlencode(params),{'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret});out=[]
    for a in data.get('news',[]):
        try:
            if symbol not in a.get('symbols',[]) or not start<=utc(a['created_at'])<=t or utc(a['updated_at'])>t:continue
            h=a['headline'];s=h.lower();tags=[name for name,words in [('EARNINGS',('earnings','revenue','quarter','eps')),('GUIDANCE',('guidance','outlook','forecast')),('ANALYST',('upgrade','downgrade','price target')),('M&A',('acquisition','merger','buyout')),('REGULATORY',('fda','approval','sec investigation')),('CONTRACT',('contract','partnership','deal'))] if any(w in s for w in words)]
            out.append(dict(headline=h,created=a['created_at'],updated=a['updated_at'],source=a.get('source',''),url=a.get('url',''),tags=tags or ['OTHER']))
        except (KeyError,ValueError,TypeError):continue
    return out
