import json, sqlite3, time
from pathlib import Path
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from app.quant.lab import families as F, simulation as SIM, indicators as I, conditions as C

ROOT = Path('mean-reversion-bot/backend').resolve()
RUN = ROOT / 'data/bench/lab/runs/lab_XAUUSD_20261228_150703_290e4f/results.json'
r = json.loads(RUN.read_text())
cfg = r['config']
t0=time.time()
con=sqlite3.connect(f"file:{(ROOT/'data/local.db').as_posix()}?mode=ro",uri=True)
rows=con.execute("select ts,open,high,low,close,volume from candles where symbol='XAUUSD' and timeframe=60 and ts >= '2024-12-01 23:00:00' and ts < '2026-11-23 00:00:00' order by ts").fetchall()
con.close()
records=[]
for ts,o,h,l,c,v in rows:
    dt=datetime.fromisoformat(ts).replace(tzinfo=timezone.utc)
    records.append((int(dt.timestamp()),float(o),float(h),float(l),float(c),float(v or 0)))
print('loaded',len(records),'seconds',time.time()-t0,flush=True)
df,dupes=SIM.prepare_frame(records,cfg['timezone'])
print('prepared',df.shape,'seconds',time.time()-t0,flush=True)
variants,usage=F.luxalgo_variants(cfg,60)
control=next(x for x in variants if x['key']=='exp004_b_control')
# Compute everything except the expensive full-grid percentile rank.
usage_fast={k:v for k,v in usage.items() if k!='atr_rank'}
computed,warnings=SIM.compute_series(usage_fast,df)
print('indicators',list(computed),'seconds',time.time()-t0,flush=True)
# Recreate the frozen condition in pieces: base B + NY + ATR rank cap.
# The control condition is AND(base_b, NY, VOL_OK).
children=control['entry_cond']['children']
base_ny={'op':'and','children':children[:2]}
base_mask=C.evaluate(base_ny,computed).to_numpy()
mods_utc=I.utc_minute_of_day(df).to_numpy()
entry_window=(mods_utc>=0)&(mods_utc<=1200)
candidates=np.flatnonzero(base_mask & entry_window)
print('base+NY candidates',len(candidates),'seconds',time.time()-t0,flush=True)
atr=I.atr(df,{'n':60}) if False else I.atr(df,n=60)
rank=np.full(len(df),np.nan)
w=int(cfg.get('exp003_atr_rank_window',43200))
for count,i in enumerate(candidates):
    if i+1<w or not np.isfinite(atr.iloc[i]): continue
    x=atr.iloc[i-w+1:i+1].to_numpy(dtype=float)
    rank[i]=(np.searchsorted(np.sort(x[:-1]),x[-1])+1)/len(x)
print('ranks done',time.time()-t0,flush=True)
computed['atr_rank']=pd.Series(rank,index=df.index)
mask=C.evaluate(control['entry_cond'],computed).to_numpy()
sig=np.flatnonzero(mask & (df['mod'].to_numpy()>=cfg['entry_after_min']) & (df['mod'].to_numpy()<=cfg['entry_until_min']))
first={}
for i in sig:
    first.setdefault(df['date'].iloc[i],i)
sig=np.array(sorted(first.values()))
print('signals',len(sig),'seconds',time.time()-t0,flush=True)
# Use the original simulator with a single EOD horizon to obtain entry events.
sp=dict(cfg); sp['direction']='short'; sp.update(control.get('sim_overrides') or {})
res=SIM.simulate_variant(df,computed,control['entry_cond'],sp)
print('events',len(res['events']),'trades',len(res['trades']),'seconds',time.time()-t0,flush=True)
stored=next(v for v in r['variants'] if v['key']=='exp004_b_control')['usd_accounting']['ledger']
new=sorted(res['trades'],key=lambda t:t['entry_ts']); old=sorted(stored,key=lambda t:t['entry_ts'])
print('stored',len(old),flush=True)
if len(new)==len(old):
    mismatches=[]
    for i,(a,b) in enumerate(zip(new,old)):
        if a['entry_ts']!=b['entry_ts'] or a['exit_ts']!=b['exit_ts'] or abs(a['entry_px']-b['entry_px'])>1e-6 or abs(a['exit_px']-b['exit_px'])>1e-6 or a['exit_reason']!=b['exit_reason']:
            mismatches.append((i,a,b))
    print('mismatches',len(mismatches),flush=True)
    if mismatches: print('first',mismatches[0],flush=True)
else:
    print('new first/last',new[:1],new[-1:],flush=True)
    print('old first/last',old[:1],old[-1:],flush=True)
# Save compact artifacts for subsequent exit experiments.
df.to_pickle(Path('.scratch/exp004_bars.pkl').resolve())
with open(Path('.scratch/exp004_replay.json').resolve(),'w') as f:
    json.dump({'events':res['events'],'trades':res['trades'],'candidate_count':len(candidates),'signal_count':len(sig)},f)
print('saved',time.time()-t0,flush=True)
