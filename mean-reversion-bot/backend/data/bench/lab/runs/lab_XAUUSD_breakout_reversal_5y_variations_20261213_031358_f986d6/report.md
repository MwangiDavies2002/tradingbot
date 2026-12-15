# Gold Breakout / Reversal — restored 5-year Dukascopy store, 5 pre-declared variations — lab research report

*Family*: Gold Breakout / Reversal — 5-year variations · engine gold-breakout-reversal-1 · generated 2026-12-13T03:13:58.503240+00:00

*Data*: Restored Dukascopy XAUUSD M1 (62 months) (XAUUSD, Dukascopy bid M1, re-ingested Stage 2B, None prices) — 1,772,372 unique bars, fingerprint `…`

## Verdict
**INSUFFICIENT EVIDENCE** — Hit-rate study without execution costs or fills; not a profitability claim.

## Configuration snapshot
```json
{
 "family": "gold_breakout_reversal",
 "engine": "lab",
 "name": "Gold Breakout / Reversal \u2014 restored 5-year Dukascopy store, 5 pre-declared variations",
 "data_source": "restored Dukascopy XAUUSD M1 candles (data/local.db candles table)",
 "pip_size_usd": 0.1,
 "variations_declared_in_advance": true,
 "note": "Event study: hit rates only; no execution model, spread, or P/L (study limitation)."
}
```

## Comparison (headline configurations, OOS exploratory)

| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |
|---|---|---|---|---|---|---|---|
| default | 11394 | 0 | — | — | — | — | descriptive hit-rate study; no execution model |
| cap300 | 11371 | 0 | — | — | — | — | descriptive hit-rate study; no execution model |
| rev1500 | 11394 | 0 | — | — | — | — | descriptive hit-rate study; no execution model |
| rev500 | 11394 | 0 | — | — | — | — | descriptive hit-rate study; no execution model |
| horizon12 | 11394 | 0 | — | — | — | — | descriptive hit-rate study; no execution model |

## Methodology


*Research only — no orders were placed by this run.*