# XAUUSD Level Limit paper scenario — lab research report

*Family*: level_limit_gold · engine None · generated 

*Data*: None (None, None, None prices) — 0 unique bars, fingerprint `…`

## Verdict
**INSUFFICIENT EVIDENCE** — Descriptive paper-model run. Tick-level fills and an OOS design are required before inference.

## Configuration snapshot
```json
{
 "base_lots": 1.0,
 "engine": "lab",
 "family": "level_limit_gold",
 "half_life_max_bars": 24.0,
 "history_bars": 60000,
 "max_rerolls": 1,
 "name": "XAUUSD Level Limit paper scenario",
 "order_ttl_bars": 1,
 "reroll_lots": 2.0,
 "reroll_pips": 1000,
 "signal_tf": "15m",
 "tp_pips": 1000,
 "use_regime_gate": true,
 "use_zscore_filter": true,
 "vr_max": 0.95,
 "z_min": 1.5
}
```

## Comparison (headline configurations, OOS exploratory)

| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |
|---|---|---|---|---|---|---|---|
| Level Limit Gold paper scenario | 112 | None | — | — | — | — | descriptive paper-model run; no OOS split |

## Methodology


*Research only — no orders were placed by this run.*