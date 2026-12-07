"""Display-only normalization. Missing fields never become zero; no FX inference."""
from decimal import Decimal, InvalidOperation

def val(r,*keys):
 for k in keys:
  if isinstance(r,dict) and r.get(k) is not None and r[k]!='':return r[k]
 return '—'
def amount(x):
 try:
  d=Decimal(str(x));return d if d.is_finite() else None
 except (InvalidOperation,ValueError):return None
def fmt(x):
 d=amount(x);return f'{d:,.2f}' if d is not None else '—'
def unwrap(x):
 while isinstance(x,dict) and isinstance(x.get('data'),(dict,list)):x=x['data']
 return x
def rows(x,keys):
 if isinstance(x,list):return ([r for r in x if isinstance(r,dict)],'OK' if all(isinstance(r,dict) for r in x) else 'UNKNOWN')
 if isinstance(x,dict):
  partial=any(x.get(k) for k in ('has_more','hasMore','next_cursor','next_page_token','next_page_id'))
  for k in keys:
   if k in x:
    r,s=rows(x[k],keys);return r,'PARTIAL' if partial else s
 return [],'UNKNOWN'
def dashboard(result):
 b=unwrap(result.get('balance',{}));b=b if isinstance(b,dict) else {}
 c=val(b,'total_asset_currency','currency'); cash,cs=rows(b.get('account_currency_assets',b.get('currency_assets')),('items','data'))
 pos,ps=rows(result.get('positions'),('data','positions','items','list','holdings'))
 orders,os=rows(result.get('open_orders'),('data','orders','items','list','open_orders'))
 if result.get('open_orders_error'):os='UNAVAILABLE'
 def cashrow(r):return (val(r,'currency'),fmt(val(r,'cash_balance','total_cash_balance')),fmt(val(r,'available_cash','cash_available_for_trade')),fmt(val(r,'buying_power')),fmt(val(r,'market_value')))
 def posrow(r):return (val(r,'symbol','ticker'),val(r,'currency'),val(r,'quantity','position_quantity'),fmt(val(r,'cost_price','average_cost','avg_cost')),fmt(val(r,'market_value','position_market_value')),fmt(val(r,'unrealized_profit_loss','unrealized_pnl')))
 def orderrow(r):return (val(r,'symbol'),val(r,'side'),val(r,'quantity'),val(r,'filled_quantity'),val(r,'limit_price'),val(r,'status','order_status'))
 request=result.get('preview_request',{}); response=unwrap(result.get('preview_response',{})); response=response if isinstance(response,dict) else {}
 usd=[r for r in cash if val(r,'currency')=='USD']; power=amount(val(usd[0],'buying_power')) if len(usd)==1 and cs=='OK' else None
 notional=amount(request.get('limit_price')); qty=amount(request.get('quantity')); notional=notional*qty if notional is not None and qty is not None else None
 check='ไม่ทราบ / ไม่อนุมัติ'
 if notional is not None and power is not None:check='วงเงินต่ำกว่ามูลค่าหุ้น' if power<notional else 'วงเงินครอบคลุมเฉพาะมูลค่าหุ้น (ยังไม่รวมค่าธรรมเนียม)'
 return dict(summary=f'สกุลเงินฐาน {c} | มูลค่าหลักทรัพย์ {fmt(val(b,"total_market_value"))} | เงินสดรวม {fmt(val(b,"total_cash_balance"))} | P/L {fmt(val(b,"total_unrealized_profit_loss"))}',cash=[cashrow(r) for r in cash],positions=[posrow(r) for r in pos],orders=[orderrow(r) for r in orders],states=f'เงินสด: {cs} | หุ้น: {ps} | คำสั่งค้าง: {os}',preview=f'มูลค่าคำสั่ง USD {fmt(notional)} | {check}\nค่าธรรมเนียมตาม API: {val(response,"estimated_fee","estimated_fees","total_fee")} | สถานะ API: {val(response,"status","code","message")}\nHTTP response ไม่ใช่การอนุมัติหรือการส่งคำสั่ง; ดู JSON หากรูปแบบไม่รู้จัก')
