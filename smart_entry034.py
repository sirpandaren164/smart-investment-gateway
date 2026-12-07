"""Read-only Windows 006.5 EOD fundamental screening port. No trading or certification.
Original source functions copied from 006.20 full installation; local imports of
extraction helpers removed because the helpers are included here.
"""
import copy, datetime, datetime as dt, math, re, json
from collections import defaultdict
D=dt.date.fromisoformat

V_URL='https://www.sec.gov/Archives/edgar/data/1403161/000140316126000134/v-20260930.htm'

def augment(t,data):
 if t!='V':return data
 f=data.get('facts',{}).get('us-gaap',{}); a='0001403161-26-000134'; filed='2026-11-05'
 # Only join to exact original accession and periods. Class A diluted GAAP EPS, not adjusted EPS.
 anchors=f.get('NetIncomeLoss',{}).get('units',{}).get('USD',[])
 rows=[]
 for year,eps in [(2024,9.73),(2025,10.20),(2026,12.32)]:
  start=f'{year-1}-10-01';end=f'{year}-09-30'
  if any(x.get('accn')==a and x.get('filed')==filed and x.get('start')==start and x.get('end')==end for x in anchors):
   rows.append(dict(start=start,end=end,filed=filed,accn=a,form='10-K',val=eps,source_url=V_URL,share_class='Class A diluted GAAP'))
 if not rows:return data
 data=copy.deepcopy(data);f=data['facts']['us-gaap'];f['VerifiedVisaClassADilutedEPS']={'units':{'USD/shares':rows}};return data
TAGS={'eps':('EarningsPerShareDiluted','EarningsPerShareBasicAndDiluted','DilutedEarningsLossPerShare','VerifiedVisaClassADilutedEPS'),'revenue':('RevenueFromContractWithCustomerExcludingAssessedTax','SalesRevenueNet','Revenues','RevenueFromContractWithCustomerIncludingAssessedTax','Revenue'),'ocf':('NetCashProvidedByUsedInOperatingActivities','CashFlowsFromUsedInOperatingActivities'),'capex':('PaymentsToAcquirePropertyPlantAndEquipment','PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets','PurchaseOfPropertyPlantAndEquipment','PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities','PaymentsToAcquireOtherPropertyPlantAndEquipment','PaymentsToAcquireProductiveAssets','PaymentsForConstructionInProcess'),'ni':('NetIncomeLoss','ProfitLoss','ProfitLossAttributableToOwnersOfParent')}

FORMS={'10-K','10-K/A','20-F','20-F/A','40-F','40-F/A'}

def extract(t,data):
 data=augment(t,data)
 groups=defaultdict(lambda:defaultdict(list)); diag=[]; out=[]; today=datetime.date.today().isoformat()
 for ns in ('us-gaap','ifrs-full','ifrs'):
  facts=data.get('facts',{}).get(ns,{})
  for metric,tags in TAGS.items():
   for priority,tag in enumerate(tags):
    for unit,items in facts.get(tag,{}).get('units',{}).items():
     currency=unit.split('/')[0] if metric=='eps' else unit
     if not re.fullmatch('[A-Z]{3}',currency) or (metric=='eps' and unit!=currency+'/shares'):continue
     for x in items:
      if x.get('form') not in FORMS or not all(k in x for k in ('start','end','filed','accn','val')):continue
      try: days=(datetime.date.fromisoformat(x['end'])-datetime.date.fromisoformat(x['start'])).days;v=float(x['val'])
      except (ValueError,TypeError):continue
      if not (330<=days<=400 and '2018-01-01'<=x['end']<=x['filed']<=today and math.isfinite(v)):continue
      groups[ns,currency][metric].append(dict(period=x['end'],start=x['start'],filed=x['filed'],acc=x['accn'],value=v,tag=tag,priority=priority,source_url=x.get('source_url',''),share_class=x.get('share_class','')))
 for (ns,cur),g in groups.items():
  periods=sorted({x['period'] for z in g.values() for x in z});count=0
  # Anchor current year to one accession; comparative may be from earlier filing.
  def pick(metric,period,filed,acc,strict):
   rows=[x for x in g.get(metric,[]) if x['period']==period and x['filed']<=filed and (not strict or x['acc']==acc)]
   if not rows:return None
   same=[x for x in rows if x['acc']==acc];rows=same or rows
   date=max(x['filed'] for x in rows);rows=[x for x in rows if x['filed']==date];pr=min(x['priority'] for x in rows);rows=[x for x in rows if x['priority']==pr]
   if len({(x['value'],x['start']) for x in rows})!=1:return None
   return rows[0]
  for period in periods:
   anchors=sorted({(x['filed'],x['acc']) for z in g.values() for x in z if x['period']==period})
   prior=[p for p in periods if 330<=(datetime.date.fromisoformat(period)-datetime.date.fromisoformat(p)).days<=400]
   if not prior:continue
   for filed,acc in anchors:
    current={k:pick(k,period,filed,acc,True) for k in TAGS}; old={k:pick(k,prior[-1],filed,acc,False) for k in TAGS}
    if not all(current.values()) or not all(old.values()):continue
    if len({x['start'] for x in current.values()})!=1 or len({x['start'] for x in old.values()})!=1:continue
    d={k:x['value'] for k,x in current.items()};b={k:x['value'] for k,x in old.items()}
    if min(d['capex'],b['capex'])<0:continue
    fcf=d['ocf']-d['capex'];prev=b['ocf']-b['capex'];
    growth=lambda v,b: (v/b-1)*100 if b>0 else None
    sources={k:{'current':current[k],'prior':old[k]} for k in TAGS}
    out.append(dict(ticker=t,period_end=period,filed=filed,accession=acc,eps=d['eps'],fcf_m=fcf/1e6,eps_growth_pct=growth(d['eps'],b['eps']),revenue_growth_pct=growth(d['revenue'],b['revenue']),fcf_growth_pct=growth(fcf,prev),net_income_m=d['ni']/1e6,review_status='UNREVIEWED',price_basis='UNVERIFIED',currency=cur,taxonomy=ns,recovery='same_accession' if all(x['acc']==acc for x in old.values()) else 'prior_filing_comparative',sources=json.dumps(sources),blocker='CURRENCY/ADR REVIEW' if cur!='USD' or t=='TSM' else 'FILING/SHARE BASIS REVIEW'));count+=1
  for k in TAGS:
   z=g.get(k,[]);diag.append(dict(ticker=t,taxonomy=ns,currency=cur,metric=k,annual_facts=len(z),latest_period=max((x['period'] for x in z),default=''),tags=';'.join(sorted({x['tag'] for x in z})),candidate_count=count))
 if not diag:diag=[dict(ticker=t,taxonomy='',currency='',metric=k,annual_facts=0,latest_period='',tags='',candidate_count=0) for k in TAGS]
 return out,diag
def review(t,data,annual,tags,asof=None):
 asof=asof or dt.date.today().isoformat();out=[]
 for ns,cur in sorted({(r['taxonomy'],r['currency']) for r in annual} | {('us-gaap','USD')}):
  f=data.get('facts',{}).get(ns,{})
  rows={k:[] for k in tags}
  for k,ts in tags.items():
   for rank,tag in enumerate(ts):
    for x in f.get(tag,{}).get('units',{}).get(cur+'/shares' if k=='eps' else cur,[]):
     if x.get('form') not in ('10-K','10-K/A','10-Q','10-Q/A','20-F','20-F/A') or not all(i in x for i in ('start','end','filed','accn','val')):continue
     if not '2023-01-01'<=x['end']<=x['filed']<=asof:continue
     days=(D(x['end'])-D(x['start'])).days+1
     if not 70<=days<=400 or not math.isfinite(x['val']):continue
     rows[k].append({**x,'tag':tag,'rank':rank,'days':days})
  anchors=sorted({(x['end'],x['filed'],x['accn']) for r in rows.values() for x in r if 70<=x['days']<=300 and x['form'].startswith('10-Q')},reverse=True)
  def pick(k,acc,end,start=None,days=None):
   rr=[x for x in rows[k] if x['accn']==acc and x['end']==end and (start is None or x['start']==start) and (days is None or abs(x['days']-days)<=8)]
   if not rr:return None
   rank=min(x['rank'] for x in rr);rr=[x for x in rr if x['rank']==rank]
   return rr[0] if len({(x['start'],x['val']) for x in rr})==1 else None
  for end,filed,acc in anchors:
   aa=[r for r in annual if r['taxonomy']==ns and r['currency']==cur and r['filed']<=filed and 65<=(D(end)-D(r['period_end'])).days<=300]
   if not aa:continue
   a=max(aa,key=lambda r:(r['period_end'],r['filed'])); import json
   src=json.loads(a['sources']);start=(D(a['period_end'])+dt.timedelta(days=1)).isoformat();days=(D(end)-D(start)).days+1
   # prior comparative YTD end and start must match prior fiscal year within one week
   oldstart=src['eps']['current']['start']; oldends=sorted({x['end'] for r in rows.values() for x in r if x['accn']==acc and x['start']==oldstart and abs(x['days']-days)<=8 and 350<=(D(end)-D(x['end'])).days<=380})
   if not oldends:continue
   oldend=oldends[-1]; now={k:pick(k,acc,end,start,days) for k in tags};old={k:pick(k,acc,oldend,oldstart,days) for k in tags}
   if not all(now.values()) or not all(old.values()):continue
   vals={k:src[k]['current']['value']+now[k]['val']-old[k]['val'] for k in tags}
   if min(vals['capex'],now['capex']['val'],old['capex']['val'])<0:continue
   out.append(dict(ticker=t,currency=cur,period_end=end,filed=filed,annual_end=a['period_end'],accession=acc,eps_ttm_approx=vals['eps'],revenue_ttm=vals['revenue'],ocf_ttm=vals['ocf'],capex_ttm=vals['capex'],fcf_ttm=vals['ocf']-vals['capex'],ni_ttm=vals['ni'],status='REVIEW ONLY: EPS ADDITIVITY / SHARE BASIS / TAG SCOPE',sources=json.dumps(dict(annual=src,current_ytd=now,prior_ytd=old))));break
 return out
EXCLUDED={'Financials','Real Estate'}

def summarize(t,raw,day):
 day=str(day);asof=(D(day)-dt.timedelta(days=1)).isoformat()
 annual,_=extract(t,raw)
 a=[x for x in annual if x['currency']=='USD' and x['taxonomy']=='us-gaap' and x['filed']<=asof]
 if not a:return dict(status='NO USD GAAP ANNUAL')
 latest=max(a,key=lambda x:(x['period_end'],x['filed']))
 ttm=[x for x in review(t,raw,a,TAGS,asof=asof) if x['currency']=='USD' and x['filed']<=asof and x['annual_end']==latest['period_end']]
 age=(D(day)-D(latest['period_end'])).days
 if ttm:
  z=max(ttm,key=lambda x:(x['period_end'],x['filed']))
  period=z['period_end'];filed=z['filed'];acc=z['accession'];eps=z['eps_ttm_approx'];ni=z['ni_ttm'];fcf=z['fcf_ttm'];basis='TTM EPS APPROX';rev=z['revenue_ttm']
 elif 0<=age<=150:
  period=latest['period_end'];filed=latest['filed'];acc=latest['accession'];eps=latest['eps'];ni=latest['net_income_m']*1e6;fcf=latest['fcf_m']*1e6;basis='FY';rev=json.loads(latest['sources'])['revenue']['current']['value']
 else:return dict(status='STALE / TTM INCOMPLETE',period=latest['period_end'],filed=latest['filed'])
 if not 0<=(D(day)-D(period)).days<=150:return dict(status='STALE / TTM INCOMPLETE',period=period,filed=filed)
 growth=latest['revenue_growth_pct']
 if not all(isinstance(x,(int,float)) and math.isfinite(x) for x in (eps,ni,fcf,rev,growth)) or rev<=0:return dict(status='INCOMPLETE METRICS',period=period,filed=filed)
 return dict(status='REVIEW ONLY',period=period,filed=filed,accession=acc,basis=basis,eps=eps,ni=ni,fcf=fcf,rev=rev,growth=growth,annual_period=latest['period_end'],source='SEC companyfacts; share basis unverified')

def evaluate(r,f,day):
 if not f:return dict(status='NOT SCANNED')
 try:
  if not 0<=(D(str(day))-D(f['asof'])).days<=7:return dict(status='CACHE OLD')
  if f['status']!='REVIEW ONLY':return dict(status=f['status'])
  if not 0<=(D(str(day))-D(f['period'])).days<=150 or f['filed']>=str(day):return dict(status='FILING STALE / FUTURE')
  if r['sector'] in EXCLUDED:return dict(status='SECTOR REVIEW')
  if f['eps']<=0 or f['ni']<=0 or f['fcf']<=0:return dict(status='NONPOSITIVE EARNINGS / FCF')
  ey=f['eps']/r['price']; fy=ey*f['fcf']/f['ni'];margin=f['fcf']/f['rev'];g=f['growth']
  if not all(math.isfinite(x) for x in (ey,fy,margin,g)):return dict(status='INVALID METRICS')
  clip=lambda x:max(0.,min(1.,x))
  quality=100*(.4*clip(margin/.20)+.3*clip((g+5)/20)+.3*clip(f['fcf']/f['ni']/1.2))
  value=100*(.5*clip(ey/.08)+.5*clip(fy/.08))
  score=.45*quality+.40*value+.15*clip(r['score'])*100
  return dict(status='VALUE WATCH' if min(ey,fy)>=.025 and g>=-5 else 'REVIEW / LOW YIELD',ey=ey,fy=fy,quality=quality,value=value,combined=score,basis=f['basis'],period=f['period'],filed=f['filed'],accession=f['accession'],growth=g,margin=margin)
 except (KeyError,TypeError,ValueError,ZeroDivisionError):return dict(status='INVALID METRICS')
