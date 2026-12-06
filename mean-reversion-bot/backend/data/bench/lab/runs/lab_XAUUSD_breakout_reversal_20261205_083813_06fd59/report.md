# XAUUSD prior-level 1,000-pip reversal ? one-year sample — lab research report

*Family*: Gold Breakout / 1,000-Pip Reversal Event Study · engine gold-breakout-reversal-1 · generated 2026-12-05T09:00:13.879843+00:00

*Data*: Connected MT5 demo · XAUUSD M1 (XAUUSD, connected MT5 demo, bid OHLC prices) — 400,000 unique bars, fingerprint `b49520c5a4d75b2f…`

## Verdict
**INSUFFICIENT EVIDENCE** — This event study estimates historical price-move frequency only; it does not establish executable strategy profitability.

## Configuration snapshot
```json
{
 "engine": "lab",
 "family": "gold_breakout_reversal",
 "history_bars": 400000,
 "horizon_hours": 24,
 "max_breakout_pips": 500,
 "name": "XAUUSD prior-level 1,000-pip reversal ? one-year sample",
 "pip_size_usd": 0.1,
 "reversal_pips": 1000
}
```

## Comparison (headline configurations, OOS exploratory)

| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |
|---|---|---|---|---|---|---|---|
| XAUUSD prior-level 1,000-pip reversal ? one-year sample | 2565 | None | — | — | — | — | descriptive M1 event study; overlapping levels; no execution model |

## Methodology

- **levels**: `"Previous session and completed prior day, week, and month highs/lows; each level counted at its first breakout."`
- **breakout**: `"First M1 high/low that trades beyond a published level."`
- **qualifying breakout**: `"Initial extension is no more than 500 pips from the level."`
- **reversal**: `"Move of 1000 pips from the running breakout extreme in the opposite direction."`
- **time horizon**: `"24 elapsed hours after the breakout."`
- **pip size usd**: `0.1`
- **price basis**: `"MT5 completed M1 bid OHLC; not tick replay or executable fills."`

*Research only — no orders were placed by this run.*

## Event-study results

```json
{
  "breakout_events": 2565,
  "qualifying_breakouts": 2541,
  "reversal_hits": 353,
  "observed_qualifying": 2536,
  "right_censored": 5,
  "outcomes": {
    "breakout_over_500_before_reversal": 1107,
    "no_reversal_within_horizon": 1071,
    "reversal_hit": 353,
    "breakout_over_500_initial": 24,
    "ambiguous_same_m1_bar": 5,
    "right_censored_end_of_data": 5
  },
  "conservative_hit_rate": 0.1391955835962145,
  "wilson_95_ci": [
    0.12626823146973387,
    0.153214354482812
  ],
  "by_level": {
    "prior_asia_high": {
      "breakout_events": 261,
      "qualifying_breakouts": 261,
      "reversal_hits": 29,
      "observed_qualifying": 260,
      "conservative_hit_rate": 0.11153846153846154
    },
    "prior_asia_low": {
      "breakout_events": 290,
      "qualifying_breakouts": 286,
      "reversal_hits": 39,
      "observed_qualifying": 286,
      "conservative_hit_rate": 0.13636363636363635
    },
    "prior_day_high": {
      "breakout_events": 306,
      "qualifying_breakouts": 303,
      "reversal_hits": 26,
      "observed_qualifying": 302,
      "conservative_hit_rate": 0.08609271523178808
    },
    "prior_day_low": {
      "breakout_events": 349,
      "qualifying_breakouts": 345,
      "reversal_hits": 62,
      "observed_qualifying": 345,
      "conservative_hit_rate": 0.17971014492753623
    },
    "prior_london_high": {
      "breakout_events": 264,
      "qualifying_breakouts": 263,
      "reversal_hits": 33,
      "observed_qualifying": 261,
      "conservative_hit_rate": 0.12643678160919541
    },
    "prior_london_low": {
      "breakout_events": 289,
      "qualifying_breakouts": 286,
      "reversal_hits": 50,
      "observed_qualifying": 286,
      "conservative_hit_rate": 0.17482517482517482
    },
    "prior_month_high": {
      "breakout_events": 6,
      "qualifying_breakouts": 5,
      "reversal_hits": 0,
      "observed_qualifying": 5,
      "conservative_hit_rate": 0.0
    },
    "prior_month_low": {
      "breakout_events": 13,
      "qualifying_breakouts": 13,
      "reversal_hits": 0,
      "observed_qualifying": 13,
      "conservative_hit_rate": 0.0
    },
    "prior_ny_high": {
      "breakout_events": 335,
      "qualifying_breakouts": 331,
      "reversal_hits": 37,
      "observed_qualifying": 330,
      "conservative_hit_rate": 0.11212121212121212
    },
    "prior_ny_low": {
      "breakout_events": 352,
      "qualifying_breakouts": 349,
      "reversal_hits": 65,
      "observed_qualifying": 349,
      "conservative_hit_rate": 0.18624641833810887
    },
    "prior_week_high": {
      "breakout_events": 42,
      "qualifying_breakouts": 42,
      "reversal_hits": 4,
      "observed_qualifying": 42,
      "conservative_hit_rate": 0.09523809523809523
    },
    "prior_week_low": {
      "breakout_events": 58,
      "qualifying_breakouts": 57,
      "reversal_hits": 8,
      "observed_qualifying": 57,
      "conservative_hit_rate": 0.14035087719298245
    }
  }
}
```
