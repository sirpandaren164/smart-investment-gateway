"""Shared EOD watch-only snapshot; no brokerage or paper account state."""
import threading,time,copy,uuid
from datetime import date
import entry00610 as entry
import smart_entry034 as fundamental

def ranked(rows,funds,day):
    # Windows 006.5 fundamental ordering and 006.10 plan/rank. EOD only.
    rs=[dict(r,fund=fundamental.evaluate(r,funds.get(r['symbol']),day)) for r in rows]
    rs.sort(key=lambda r:(0 if r['fund']['status']=='VALUE WATCH' else 1 if 'combined' in r['fund'] else 2,-r['fund'].get('combined',0),-r['score'],r['symbol']))
    shortlist=rs[:30]; pairs=[(r,entry.plan(r,None,'NOT MONITORING',None,None,day)) for r in shortlist]
    return [dict(r,plan=z) for r,z in entry.rank(pairs)[:10]],len(shortlist),sum(r['fund']['status']=='VALUE WATCH' for r in rs)

class Service:
    def __init__(self,start,batch,fund):
        self.start=start;self.batch=batch;self.fund=fund;self.lock=threading.RLock();self.state=None
    def get(self):
        with self.lock:return copy.deepcopy(self.state) if self.state else {'phase':'EMPTY'}
    def begin(self,fresh=False):
        a=self.start();day=a['day'];syms=[r['symbol'] for r in a['symbols']]
        if len(syms)!=len(set(syms)):raise ValueError('Universe duplicate')
        with self.lock:
            if self.state and self.state['phase']=='RUNNING':return self.get()
            if not fresh and self.state and self.state['phase']=='DONE' and self.state['day']==day and self.state['symbols']==syms:return self.get()
            self.state=dict(phase='RUNNING',snapshot=uuid.uuid4().hex,day=day,cutoff=a['cutoff'],symbols=syms,total=len(syms),valid=0,price_done=0,sec_done=0,checked=0,rows=[],fundStatus={},errors={},source='Windows EOD rank + SEC TTM + ATR plan · WATCH ONLY',smart=True,coverage_ok=False)
            threading.Thread(target=self.run,args=(a,fresh),daemon=True).start()
            return self.get()
    def update(self,**kw):
        with self.lock:self.state.update(kw)
    def run(self,a,fresh):
        day=a['day'];syms=[r['symbol'] for r in a['symbols']];rank=[];funds={};valid=0;errors={};counts={};checked=0
        try:
            for i in range(0,len(syms),25):
                group=syms[i:i+25];r=self.batch({'symbols':group,'day':day,'fresh':fresh})
                if r['day']!=day or r['symbols']!=group:raise ValueError('EOD mismatch')
                valid+=r['valid'];rank.extend(r['rows']);errors.update(r['errors']);self.update(price_done=i+len(group),valid=valid,errors=errors.copy())
            for i,s in enumerate(syms,1):
                try:
                    f=self.fund(s,day);status=f.get('status','MISSING');funds[s]=f
                    if status=='MISSING' or status.startswith('FETCH'):raise ValueError('SEC missing')
                    checked+=1
                except Exception:status='FETCH / DATA ERROR'
                counts[status]=counts.get(status,0)+1;self.update(sec_done=i,checked=checked,fundStatus=counts.copy())
            # Reject mixed sessions even if a new session completed mid scan.
            if self.start()['day']!=day:raise ValueError('EOD session changed; rescan')
            rows,shortlist,valueCount=ranked(rank,funds,day)
            ok=valid/len(syms)>=.9 and checked/len(syms)>=.9
            self.update(phase='DONE',rows=rows,shortlist=shortlist,valueCount=valueCount,coverage_ok=ok,finished=time.time())
        except Exception as e:self.update(phase='ERROR',error=type(e).__name__+': '+str(e)[:150],rows=[])
