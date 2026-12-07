"""Display-only research levels. Never writes ledger, triggers orders or reads live quotes."""
import math
from decimal import Decimal, ROUND_FLOOR
from costs035 import fee,SLIP,TAX

TARGET_YIELD=.05
ENTRY_DISCOUNT=.03
BUDGET=75.

def positive(x):
 return isinstance(x,(float,int)) and not isinstance(x,bool) and math.isfinite(x) and x>0

def floor_cents(x):
 return float(Decimal(str(x)).quantize(Decimal('.01'),rounding=ROUND_FLOOR))

def sale_gain(qty,basis,price):
 gross=qty*price*(1-SLIP);gain=gross-fee(gross)-basis
 return gain-max(0,gain)*TAX

def exit_price(qty,basis):
 if not positive(qty) or not positive(basis):return None
 def ok(cents):
  net=sale_gain(qty,basis,cents/100)
  return net>=.20*basis and net>5
 lo=1;hi=max(2,math.ceil(basis/qty*150))
 for _ in range(60):
  if ok(hi):break
  hi*=2
 else:return None
 while lo<hi:
  mid=(lo+hi)//2
  if ok(mid):hi=mid
  else:lo=mid+1
 return lo/100

def levels(r,holding=None):
 f=r.get('fund',{});p=r.get('price');ey=f.get('ey');fy=f.get('fy');growth=f.get('growth');entry=None;ceiling=None;why='ข้อมูลพื้นฐานไม่พอ / ไม่ผ่านเกณฑ์สำหรับคำนวณราคาเข้า';basis_note='ไม่มีต้นทุนซื้ออ้างอิง';target=None;qty=None;basis=None
 if positive(p) and positive(ey) and positive(fy) and f.get('status') in ('VALUE WATCH','REVIEW / LOW YIELD') and isinstance(growth,(int,float)) and math.isfinite(growth) and growth>=-5:
  ceiling=floor_cents(p*min(ey,fy)/TARGET_YIELD)
  entry=floor_cents(min(p*(1-ENTRY_DISCOUNT),ceiling))
  if entry<=0:entry=None
  why='ราคาปิดลด 3% หรือเพดานที่ EY และ FCF yield proxy ถึง 5% ทั้งคู่ เลือกค่าต่ำกว่า (เกณฑ์สมมติใหม่สำหรับดูเท่านั้น)'
 if holding is not None:
  if positive(holding.get('qty')) and positive(holding.get('basis')):
   qty=holding['qty'];basis=holding['basis'];basis_note='ต้นทุนจริงในบัญชี Smart Entry (Paper)'
  else:basis_note='ต้นทุน Paper ไม่ครบ ไม่คำนวณเป้าขาย'
 elif entry is not None:
  qty=math.floor(BUDGET/entry*1e5)/1e5
  if qty>0:
   gross=qty*entry*(1+SLIP);basis=gross+fee(gross);basis_note='สมมติซื้อที่ราคาเข้า ด้วยขนาดรายการอ้างอิง $75 (ก่อนต้นทุน)'
 if positive(qty) and positive(basis):target=exit_price(qty,basis)
 return dict(entry=entry,ceiling=ceiling,target=target,why=why,basis_note=basis_note,qty=qty,basis=basis)

def money(v):return '—' if v is None else f'${v:,.2f}'

def description(plan):
 return ('ราคาเข้าที่ควรรอ: '+money(plan['entry'])+' | เพดาน Value: '+money(plan['ceiling'])+'\n'+plan['why']+'\nเป้าขายสุทธิ 20%: '+money(plan['target'])+'\n'+plan['basis_note']+' • หลัง fee, slippage และภาษีจำลอง; กำไรต้องมากกว่า $5\nไม่ใช่แนวรับจากกราฟ / มูลค่ายุติธรรม / การรับประกันราคาหรือคำสั่งซื้อขาย')
