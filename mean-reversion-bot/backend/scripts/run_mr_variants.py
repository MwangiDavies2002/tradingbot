"""Stage 2B driver: run the four mean-reversion templates on the continuous
XAUUSD span through POST /api/research-lab/runs (the page's endpoint), using
each template's schema default_config exactly as the LabBuilder UI does.
Polls until each run finishes; the global lab lock serialises execution.
"""
import json
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000/api/research-lab"
DATASET_ID = "701d3265-1f61-4e7f-96ad-ec4faf8d44b4"
TEMPLATES = ["bollinger_band", "vwap", "zscore", "rsi"]


def api(path, body=None, timeout=290):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except urllib.error.HTTPError as e:
        return {"_http_error": e.code, "detail": e.read().decode()[:400]}


def main() -> None:
    for tpl in TEMPLATES:
        schema = api(f"/families/mean_reversion/schema?template={tpl}")
        cfg = dict(schema.get("default_config") or {})
        # The family default cost scenarios are Germany-40 index points
        # (point = 0.01); on XAUUSD they would mean $2.50-$15.00 spreads.
        # Recalibrate to realistic gold bid/ask spreads in price units.
        cfg["cost_scenarios"] = {"zero": 0.0, "optimistic": 0.25,
                                 "snapshot": 0.40, "stressed": 0.70,
                                 "pessimistic": 1.00}
        cfg["slippage_pts"] = 0.05
        cfg["name"] = f"{tpl} XAUUSD M1 5y goldcal"
        r = api("/runs", {"dataset_ids": [DATASET_ID], "config": cfg,
                          "force": True})
        if "_http_error" in r:
            print(f"{tpl}: POST failed {r['_http_error']}: {r['detail']}", flush=True)
            continue
        run = r["runs"][0]
        run_id = run["run_id"]
        print(f"{tpl}: started {run_id}", flush=True)
        while True:
            time.sleep(10)
            status = api(f"/runs/{run_id}")
            run = status.get("run", status)
            if run.get("status") in ("done", "failed"):
                print(f"{tpl}: {run_id} -> {run['status']}"
                      + (f" error={run.get('error')}" if run.get("status") == "failed" else
                         f" events={run.get('events_n')} duration={run.get('duration_s')}s"),
                      flush=True)
                break
    print("ALL RUNS FINISHED", flush=True)


if __name__ == "__main__":
    main()
