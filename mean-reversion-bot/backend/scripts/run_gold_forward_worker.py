"""CLI entrypoint for the Gold Breakout forward paper-testing worker.

Usage (run from backend/):
    ../.venv-mt5/Scripts/python.exe scripts/run_gold_forward_worker.py [--once]

The worker is signal-only: it never places orders. It writes:
  data/gold_forward.sqlite3       ledger (signals / notifications / paper_trades)
  data/gold_forward_status.json   live status for readiness checks
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.quant.gold_forward_worker import LEDGER_PATH, STATUS_PATH, GoldForwardWorker, eat  # noqa: E402

DEFAULT_CANDIDATES = ["A", "B", "C", "D", "E", "F"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--candidates", nargs="+", default=DEFAULT_CANDIDATES,
                    help="forward candidate ids (default: A B C D E F)")
    ap.add_argument("--once", action="store_true", help="run a single cycle and exit")
    ap.add_argument("--no-notify", action="store_true", help="disable toast notifications")
    ap.add_argument("--poll", type=int, default=20, help="seconds between cycles (default 20)")
    ap.add_argument("--bars", type=int, default=40_000, help="closed M1 bars per cycle")
    args = ap.parse_args()

    worker = GoldForwardWorker(args.candidates, notify=not args.no_notify,
                               poll_seconds=args.poll, bars=args.bars)

    STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)

    def _sigterm(_sig, _frm):
        print("shutting down …", flush=True)
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _sigterm)
    signal.signal(signal.SIGTERM, _sigterm)

    # stamp pid into status immediately so start scripts can verify liveness
    import time
    worker.run_once()  # first cycle also writes status (pid injected below)
    status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    status["pid"] = os.getpid()
    STATUS_PATH.write_text(json.dumps(status, indent=1), encoding="utf-8")

    print(f"[{eat(time.time())} EAT] gold_forward worker pid={os.getpid()} "
          f"candidates={','.join(args.candidates)} ledger={LEDGER_PATH}", flush=True)

    if args.once:
        return 0
    try:
        worker.run_forever()
    except SystemExit:
        status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        status["pid"] = None
        status["stopped_at_eat"] = eat(time.time())
        STATUS_PATH.write_text(json.dumps(status, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
