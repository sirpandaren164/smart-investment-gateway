"""Read-only Top 10 research ranking and hypothetical single-idea sizing. No order paths."""
import math
import price_plan0069 as pp
import levels00610 as lv
from costs035 import fee,SLIP

def number(x):
 try:
  n=float(x);return n if math.isfinite(n) else None
 except (TypeError,ValueError):return None

def clip(x):return max(0.,min(1.,x))
def money(x):return pp.money(x)
def percent(x):return '—' if x is None else f'{100*x:.1f}%'

def plan(row,quote,guard,market,state,day,held=None):
 f=row.get('fund',{});base=pp.levels(row,held);tech=lv.technical(row,base['ceiling']);hi=tech['high'];lo=tech['low'];base=dict(base,entry=hi,target=None,legacy_target=None,qty=None,basis=None);base['basis_note']='ยังไม่มีต้นทุนสมมติ'
 if held and pp.positive(held.get('qty')) and pp.positive(held.get('basis')):base.update(qty=held['qty'],basis=held['basis'],basis_note='ต้นทุนจริง Smart Entry (Paper)')
 elif not held and hi:
  qty=math.floor(75/(hi*(1+SLIP)*1.003)*1e5)/1e5;gross=qty*hi*(1+SLIP)
  if qty>0:base.update(qty=qty,basis=gross+fee(gross),basis_note='สมมติซื้อที่เพดานเข้า ด้วยงบอ้างอิง $75 รวมต้นทุน')
 p=number((quote or {}).get('price'));valid=bool(p and p>0 and guard in ('RECENT / NOT CERTIFIED','EXT WATCH / UNVERIFIED') and market and str(market.get('eod'))==str(day))
 # Only current-session quote may classify distance; EOD is a separate planning reference.
 ref=p if valid else number(row.get('price'));gap=max(0.,1-hi/ref) if hi and ref and ref>0 else None
 if not hi or f.get('status')!='VALUE WATCH':status='REVIEW';why=tech['why'] if f.get('status')=='VALUE WATCH' else 'พื้นฐานหรือเกณฑ์ Value ยังไม่ผ่าน'
 elif not valid:status='WAIT DATA';why='ราคาอ้างอิง EOD เท่านั้น; Snapshot ยังไม่ผ่าน guard'
 elif p<lo:status='REVIEW DIP';why='ต่ำกว่าช่วงเข้า ต้องทบทวนสาเหตุราคาลด'
 elif p<=hi:status='IN ZONE';why='ราคาอยู่ในช่วงทดลอง (ยังไม่รับรองคำสั่ง)'
 elif gap<=.02:status='NEAR ENTRY';why='ราคาใกล้เพดานเข้าภายใน 2%'
 else:status='WAIT PRICE';why='ราคายังสูงกว่าช่วงเข้า'
 if held:status='HELD';why='ถืออยู่ใน Smart Entry; ประเมินกำไรจากต้นทุนจริง'
 vol=number(row.get('vol'));dd=number(row.get('dd'));q=number(f.get('quality'));v=number(f.get('value'));spread=number((quote or {}).get('spread'))
 if spread is None and valid:
  b=number((quote or {}).get('bid'));a=number((quote or {}).get('ask'))
  if b and a and 0<b<=a:spread=(a-b)/((a+b)/2)
 timing=clip(1-gap/.10) if gap is not None else 0
 if ref and lo and ref<lo:timing=0
 risk=clip(1-vol/.60) if vol is not None and vol>=0 else 0
 liquidity=clip(1-spread/.005) if valid and spread is not None and spread>=0 else None
 # Missing liquidity receives no points; report coverage separately.
 score=None;coverage=0
 if q is not None and v is not None and hi and vol is not None and vol>=0:
  parts=[(.30,clip(q/100)),(.30,clip(v/100)),(.20,timing),(.15,risk)]
  if liquidity is not None:parts.append((.05,liquidity))
  coverage=sum(w for w,_ in parts);score=100*sum(w*x for w,x in parts)/coverage
 # Budget preview, per idea, not an executable order; always use weak reserve/exposure caps.
 budget=None;budget_reason='ยังไม่มีบัญชี Paper / ข้อมูลวันเดียวกัน'
 if isinstance(state,dict) and str(state.get('last'))==str(day):
  account=state.get('account',{});cash=number(account.get('cash'));positions=account.get('positions',{});pending=state.get('pending',[])
  marks=[(number(z.get('qty')),number(z.get('mark'))) for z in positions.values()];peakvals=[number(z.get('nav')) for z in state.get('history',[])];peak=max([1000.]+[x for x in peakvals if x is not None]);nav=peakvals[-1] if peakvals else None
  if cash is not None and cash>=0 and all(qty is not None and qty>=0 and mark is not None and mark>0 for qty,mark in marks) and nav is not None:
   exposure=sum(qty*mark for qty,mark in marks);gross=cash+exposure;reserved=76*sum(x.get('action')=='BUY' for x in pending)
   if held or any(x.get('ticker')==row.get('symbol') and x.get('action')=='BUY' for x in pending):budget_reason='ถืออยู่หรือมี BUY รอแล้ว'
   elif nav/peak<=.90:budget_reason='DD ถึง 10% • หยุดซื้อเพิ่ม'
   elif hi and vol and vol>0 and f.get('status')=='VALUE WATCH' and gross>0:
    # gross order budget includes costs, conservative cash/exposure; volatility uses solo risk proxy only.
    cap=min(75.,gross*.08,gross*.07/vol,cash-gross*.55-reserved,gross*.20-exposure-reserved)
    if cap>=20:
     qty=math.floor(cap/(hi*(1+SLIP)*1.003)*1e5)/1e5;grosscost=qty*hi*(1+SLIP);cost=grosscost+fee(grosscost)
     if qty>0 and 20<=cost<=cap:
      budget=cost;budget_reason='ต่อหุ้น (ไม่ใช่ยอดรวม) • สำรอง 55% / หุ้นรวม 20% / vol proxy';base=dict(base,qty=qty,basis=cost,basis_note='สมมติซื้อที่เพดานเข้า ตามงบแนะนำรวมต้นทุน')
    if budget is None:budget_reason='เงินสำรอง / exposure / ความเสี่ยงจำกัดงบต่ำกว่า $20'
 # Adaptive exits: nearest observed overhead resistance and second distinct level.
 # For a holding, use current EOD as reference; don't offer an exit at a loss.
 if held and base['qty'] and base['basis']:
  trow=dict(row);h=row.get('levels610') or {};p0=number(row.get('price'));ar=number(h.get('atr'));rr=sorted([(n,float(x)) for n,x in h.get('resistance',[]) if lv.positive(x) and p0 and float(x)>p0],key=lambda x:x[1]) if h.get('version')==1 and h.get('date')==str(row.get('date')) else []
  distinct=[]
  for name,x in rr:
   if not distinct or x-distinct[-1][1]>=max(.01,.25*(ar or 0)):distinct.append((name,x))
  tech.update(t1=lv.cents(distinct[0][1]) if distinct else None,t1_name=distinct[0][0] if distinct else None,t2=lv.cents(distinct[1][1]) if len(distinct)>1 else None,t2_name=distinct[1][0] if len(distinct)>1 else None)
 qty,basis=base['qty'],base['basis'];net1=net2=loss=None;rr=None
 if qty and basis:
  base['legacy_target']=pp.exit_price(qty,basis)
  for j in (1,2):
   target=tech[f't{j}'];g=pp.sale_gain(qty,basis,target) if target else None
   if j==1:net1=g
   else:net2=g
  if net1 is not None and net1>0:base['target']=tech['t1']
  # If first barrier is not profitable don't promote a further barrier as the primary target.
  if tech['risk'] and not held:
   loss=max(0.,-pp.sale_gain(qty,basis,tech['risk']))
   if loss>0 and net1 is not None and net1>0:rr=net1/loss
 # Return is a conditional scenario not an expected return / probability estimate.
 upside=net1/basis if net1 is not None and basis else None
 ceiling=base['ceiling'];cushion=1-hi/ceiling if hi and ceiling else None
 if not held and hi and (net1 is None or net1<=0 or rr is None or rr<1.5):
  status='REVIEW R/R';why='แนวต้านแรกไม่มี / กำไรสุทธิไม่คุ้มความเสี่ยงจำลอง (R/R < 1.5)'
 if not held and (status=='REVIEW R/R' or f.get('status')!='VALUE WATCH'):budget=None;budget_reason='ยังไม่เสนอจัดสรร: แนวต้าน / R/R หรือพื้นฐานไม่ผ่าน'
 if not held and budget is not None and net1 is not None and net1<=5:budget=None;budget_reason='กำไรที่แนวต้านแรกไม่ถึงขั้นต่ำ $5 ของบัญชีเดิม'
 if not held and not str(row.get('review','')).startswith('REVIEW RECORD'):
  budget=None;budget_reason='WATCH ONLY • ยังไม่มีบันทึกตรวจรับรองหุ้น'
 # Same weighting across candidates; missing spread lowers coverage, not artificially inflating score.
 if score is not None:score*=coverage
 return dict(base=base,tech=tech,net1=net1,net2=net2,rr=rr,loss=loss,low=lo,high=hi,ref=ref,live=valid,gap=gap,status=status,why=why,score=score,coverage=coverage,budget=budget,budget_reason=budget_reason,spread=spread,upside=upside,cushion=cushion,dd=dd,vol=vol)

def rank(items):
 # Comparison only, no influence on existing monitoring universe or ledger.
 priority={'IN ZONE':0,'NEAR ENTRY':1,'WAIT PRICE':2,'WAIT DATA':3,'REVIEW DIP':4,'REVIEW R/R':5,'REVIEW':6,'HELD':7}
 return sorted(items,key=lambda z:(z[1]['score'] is None, priority.get(z[1]['status'],9),-(z[1]['score'] if z[1]['score'] is not None else z[0].get('fund',{}).get('combined',0)),z[0]['symbol']))
