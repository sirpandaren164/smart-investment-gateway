"""EOD-derived price references, on a consistent latest raw-close share basis.
No prediction or trade execution. Only data available through requested EOD.
"""
import math
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING

def positive(x):
 try:
  v=float(x);return v if math.isfinite(v) and v>0 else None
 except (ValueError,TypeError):return None

def cents(x,up=False):
 return float(Decimal(str(x)).quantize(Decimal('.01'),rounding=ROUND_CEILING if up else ROUND_FLOOR))

def history(h,end):
 import pandas as pd
 import numpy as np
 # Dividend/split adjusted OHLC converted to current unadjusted share basis.
 z=h.loc[[t.date()<=end for t in h.index],['Close','Adj Close','High','Low']].sort_index();z=z[~z.index.duplicated(keep='last')].dropna().tail(252)
 if len(z)<201 or z.index[-1].date()!=end or not np.isfinite(z.values).all() or (z<=0).any().any() or (z.High<z.Low).any():raise ValueError('OHLC history incomplete')
 p=float(z.Close.iloc[-1]);a=z['Adj Close'];factor=(a/z.Close)*(p/float(a.iloc[-1]));c=a*p/float(a.iloc[-1]);hi=z.High*factor;lo=z.Low*factor
 prev=c.shift();tr=pd.concat([hi-lo,(hi-prev).abs(),(lo-prev).abs()],axis=1).max(axis=1);atr=float(tr.tail(14).mean())
 if not positive(atr):raise ValueError('ATR unavailable')
 # Use completed bars BEFORE current day for swing detection; latest close for SMA.
 lows=lo.iloc[:-1];highs=hi.iloc[:-1];s=[];r=[]
 for n in (20,60,120):
  s.append((f'Low {n}D',float(lows.tail(n).min())));r.append((f'High {n}D',float(highs.tail(n).max())))
 for n in (50,200):s.append((f'SMA{n}',float(c.tail(n).mean())))
 # Confirmed local extrema only (2 later bars available); last 60 completed sessions.
 for i in range(max(2,len(lows)-60),len(lows)-2):
  if lows.iloc[i]==lows.iloc[i-2:i+3].min():s.append(('Swing low '+str(lows.index[i].date()),float(lows.iloc[i])))
  if highs.iloc[i]==highs.iloc[i-2:i+3].max():r.append(('Swing high '+str(highs.index[i].date()),float(highs.iloc[i])))
 return dict(version=1,date=str(end),atr=atr,support=s,resistance=r)

def technical(row,ceiling):
 p=positive(row.get('price'));h=row.get('levels610') or {};atr=positive(h.get('atr'))
 result=dict(low=None,high=None,support=None,support_name=None,risk=None,t1=None,t2=None,t1_name=None,t2_name=None,atr=atr,why='ยังไม่มี OHLC ล่าสุดสำหรับประเมินแนวรับ/ต้าน • สแกนใหม่')
 if not (p and atr and h.get('version')==1 and h.get('date')==str(row.get('date'))):return result
 s=[(n,float(x)) for n,x in h.get('support',[]) if positive(x) and x<=p];r=[(n,float(x)) for n,x in h.get('resistance',[]) if positive(x)]
 if not s or not positive(ceiling):result['why']='ไม่มีแนวรับใต้ราคา หรือไม่มีเพดาน Value ที่ตรวจได้';return result
 name,support=max(s,key=lambda x:x[1]);result.update(support=support,support_name=name,risk=cents(max(.01,support-atr)))
 # Entry range surrounds observed support; price must not exceed valuation ceiling.
 low=cents(max(.01,support-.25*atr),True);high=cents(min(p,support+.25*atr,ceiling))
 if high<low:result['why']='เพดาน Value ต่ำกว่าโซนแนวรับ • รอข้อมูล/แนวรับใหม่';return result
 result.update(low=low,high=high,why='ช่วงแนวรับ ±0.25 ATR14 จำกัดด้วยราคา EOD และเพดาน Value')
 # Choose nearest overhead observed resistance above entry; do not skip an inconvenient level.
 candidates=sorted([(n,x) for n,x in r if x>high],key=lambda x:x[1]);distinct=[]
 for name,x in candidates:
  if not distinct or x-distinct[-1][1]>=max(.01,.25*atr):distinct.append((name,x))
 if distinct:
  n,x=distinct[0];result.update(t1=cents(x),t1_name=n)
 if len(distinct)>1:
  n,x=distinct[1];result.update(t2=cents(x),t2_name=n)
 return result
