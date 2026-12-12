"""Local asynchronous research workflows; authorization is enforced by API middleware."""
import json
import threading
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError
from app.api.routes.mt5 import local_only, get_runner
from app.api.routes.backtest import parse_uploaded_data
from app.api.json_safety import sanitize_finite
from app.quant.jobs import AnalysisJobs
from app.quant.schemas import AnalysisRequest

router = APIRouter(dependencies=[Depends(local_only)])
_lock = threading.Lock()


def jobs(request: Request):
    with _lock:
        if not hasattr(request.app.state,'analysis_jobs'):
            request.app.state.analysis_jobs = AnalysisJobs()
        return request.app.state.analysis_jobs


@router.post('/runs', status_code=202)
async def create(request: Request, store=Depends(jobs)):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data)>20*1024*1024:
            raise HTTPException(413,'Analysis input limit is 20 MB')
    try:
        body = AnalysisRequest.model_validate(json.loads(data))
        runner = get_runner(request) if body.source=='mt5' else None
        if runner is not None:
            with runner.lock:
                runner._require_connection()
        return store.create(body,runner)
    except ValidationError as exc:
        issues = [{"loc": list(issue["loc"]), "msg": issue["msg"], "type": issue["type"]}
                  for issue in exc.errors()]
        raise HTTPException(422, detail=issues) from exc
    except json.JSONDecodeError as exc:
        raise HTTPException(400, 'Request body must be valid JSON') from exc
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


@router.get('/runs')
def history(store=Depends(jobs)):
    return store.history()


class ParseRequest(BaseModel):
    # CSV text, or a base64 data URL holding an Excel/Parquet workbook —
    # the same payload shape the Analyze page posts from the file input.
    csv_data: str = Field(min_length=1, max_length=20 * 1024 * 1024)


@router.post('/parse')
def parse(body: ParseRequest):
    """Preview uploaded candles for the import-mode analysis flow.

    Parses with the exact same parser the backtest upload path uses, so the
    bars the UI previews are the bars it will send in Asset.bars on /runs.
    Returns Bar-shaped rows: timestamp (epoch seconds), open/high/low/close,
    volume. Raises 422 on unparseable or OHLC-incomplete input — never a
    fabricated success."""
    try:
        rows = parse_uploaded_data(body.csv_data)
    except ValueError as exc:
        raise HTTPException(422, f'Could not parse upload: {exc}') from exc
    if not rows:
        raise HTTPException(422, 'Upload contained no data rows')
    bars = sanitize_finite([{
        'timestamp': int(row['timestamp']),
        'open': float(row['open']),
        'high': float(row['high']),
        'low': float(row['low']),
        'close': float(row['close']),
        'volume': float(row.get('volume') or 0),
    } for row in rows])
    return {'count': len(bars), 'bars': bars}


@router.get('/runs/{run_id}')
def result(run_id: str, store=Depends(jobs)):
    try:
        store.recover()
        return store.get(run_id)
    except KeyError:
        raise HTTPException(404,'Analysis not found')


@router.get('/runs/{run_id}/artifact')
def artifact(run_id: str, store=Depends(jobs)):
    try:
        return store.get(run_id,artifacts=True)
    except KeyError:
        raise HTTPException(404,'Analysis not found')


@router.post('/runs/{run_id}/cancel')
def cancel(run_id: str, store=Depends(jobs)):
    try:
        return store.cancel(run_id)
    except KeyError:
        raise HTTPException(404,'Analysis not found')


class CandidateRequest(BaseModel):
    symbol: str = Field(min_length=1,max_length=128)


@router.post('/runs/{run_id}/candidate')
def candidate(run_id: str, body: CandidateRequest, request: Request, store=Depends(jobs)):
    try:
        evidence = store.candidate(run_id,body.symbol)
        return get_runner(request).adopt_research_candidate(evidence)
    except KeyError:
        raise HTTPException(404,'Analysis not found')
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc
