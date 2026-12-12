"""Cache ten years of FRED gold price observations (GOLDAMGBD228NLBM)."""
import json, os, sys
from datetime import date
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

key=os.environ.get("FRED_API_KEY")
if not key: raise SystemExit("Set FRED_API_KEY in the environment")
params=urlencode({"series_id":"GOLDAMGBD228NLBM","api_key":key,"file_type":"json",
                  "observation_start":f"{date.today().year-10}-01-01","sort_order":"asc"})
with urlopen("https://api.stlouisfed.org/fred/series/observations?"+params,timeout=30) as r:
    payload=json.load(r)
out=Path(__file__).resolve().parents[1]/"data"/"fred"/"GOLDAMGBD228NLBM_10y.json"
out.parent.mkdir(parents=True,exist_ok=True)
out.write_text(json.dumps(payload,indent=2),encoding="utf-8")
print(f"Saved {len(payload.get('observations',[]))} observations to {out}")
