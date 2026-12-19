"""API routes for Experiment 005 — Multi-Event Macro Research.

Mounted at /api/macro/exp005. Read-only over persisted runs plus a POST
endpoint to execute a new run. Fully isolated from Experiments 001-004.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database.sync_session import get_sync_db
from app.cross_asset_macro.models.models import Exp005Run, Exp005EventRecord, Exp005Trade

router = APIRouter(tags=["Experiment 005"])


@router.get("/runs")
def list_runs(db: Session = Depends(get_sync_db)):
    runs = db.query(Exp005Run).order_by(Exp005Run.created_at.desc()).all()
    return [
        {
            "id": r.id, "title": r.title, "status": r.status,
            "code_version": r.code_version, "created_at": r.created_at,
            "completed_at": r.completed_at, "error_message": r.error_message,
        }
        for r in runs
    ]


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_sync_db)):
    run = db.query(Exp005Run).filter(Exp005Run.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {
        "id": run.id, "title": run.title, "status": run.status,
        "code_version": run.code_version, "config_json": run.config_json,
        "provenance_json": run.provenance_json, "summary_json": run.summary_json,
        "created_at": run.created_at, "completed_at": run.completed_at,
        "error_message": run.error_message,
    }


@router.get("/runs/{run_id}/summary")
def get_summary(run_id: int, db: Session = Depends(get_sync_db)):
    run = db.query(Exp005Run).filter(Exp005Run.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"status": run.status, "summary": run.summary_json, "error": run.error_message}


@router.get("/runs/{run_id}/events")
def get_events(run_id: int, family: str = None, db: Session = Depends(get_sync_db)):
    q = db.query(Exp005EventRecord).filter(Exp005EventRecord.run_id == run_id)
    if family:
        q = q.filter(Exp005EventRecord.event_family == family.upper())
    events = q.order_by(Exp005EventRecord.scheduled_ts).all()
    return [
        {
            "id": e.id, "family": e.event_family, "component": e.component,
            "scheduled_ts": e.scheduled_ts, "actual": e.actual, "consensus": e.consensus,
            "previous": e.previous, "surprise": e.surprise, "surprise_std": e.surprise_std,
            "consensus_source": e.consensus_source, "eligible": e.eligible,
            "exclusion_reason": e.exclusion_reason, "reaction": e.reaction_json,
            "confirmation": e.confirmation_json, "split": e.split,
        }
        for e in events
    ]


@router.get("/runs/{run_id}/trades")
def get_trades(run_id: int, model: str = None, db: Session = Depends(get_sync_db)):
    q = db.query(Exp005Trade).filter(Exp005Trade.run_id == run_id)
    if model:
        q = q.filter(Exp005Trade.model == model.upper())
    trades = q.order_by(Exp005Trade.id).all()
    return [
        {
            "id": t.id, "event_id": t.event_id, "model": t.model,
            "entry_variant": t.entry_variant, "r_multiple": t.r_multiple,
            "direction": t.direction, "no_trade": t.no_trade,
            "no_trade_reason": t.no_trade_reason, "entry_ts": t.entry_ts,
            "entry_price": t.entry_price, "exit_ts": t.exit_ts, "exit_price": t.exit_price,
            "exit_reason": t.exit_reason, "stop_price": t.stop_price,
            "target_price": t.target_price, "lots": t.lots,
            "gross_pnl": t.gross_pnl, "net_pnl": t.net_pnl, "costs": t.costs_json,
            "split": t.split,
        }
        for t in trades
    ]


@router.post("/run")
def run_experiment_endpoint(db: Session = Depends(get_sync_db)):
    from app.cross_asset_macro.research.exp005.runner import Exp005Runner
    runner = Exp005Runner(db)
    try:
        return runner.run()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)[:300])
