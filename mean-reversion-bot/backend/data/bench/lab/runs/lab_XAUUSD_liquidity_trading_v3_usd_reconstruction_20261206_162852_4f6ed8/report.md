# XAUUSD Liquidity v3 ? USD reconstruction, no pyramiding ? monthly/weekly/daily scope — lab research report

*Family*: XAUUSD Liquidity v3 ? USD reconstruction (no pyramiding) · engine gold-liquidity-trading-v3-usd-reconstruction-1 · generated 2026-12-06T16:28:52.501949+00:00

*Data*: Connected MT5 demo · XAUUSD M1 (XAUUSD, connected MT5 demo / persistent local cache, bid OHLC prices) — 400,000 unique bars, fingerprint `b49520c5a4d75b2f…`

## Verdict
**INCONCLUSIVE** — The derived USD outcomes use recorded spreads and assumed slippage, but omit commission, swap, and verified historical margin; they are historical simulations, not evidence of live profitability.

## Configuration snapshot
```json
{
 "bootstrap_block_weeks": 4,
 "bootstrap_replicates": 1000,
 "capital_scenarios_usd": [
  500,
  1000,
  2000,
  5000
 ],
 "continuation_expiry_bars": 4,
 "control_exclusion_pips": 5,
 "cooldown_minutes": 60,
 "cost_model": {
  "availability": "Recorded in the exact archived MT5 M1 sample; cache fingerprint verified.",
  "broker_spec_snapshot": null,
  "commission": "Unavailable from archived records; excluded.",
  "contract_and_margin": "Contract size and historical margin are unavailable from the archived cache; margin is not calculated.",
  "median_spread_price": 0.15,
  "p90_spread_price": 0.15,
  "point_size_usd": 0.01,
  "slippage": "Assumed: 1 pip per fill for median spread and 2 pips per fill for P90 spread.",
  "spread_source": "MT5 recorded spread points multiplied by the archived MT5 symbol point.",
  "swap": "Historical financing rates unavailable; excluded."
 },
 "default_level_scope": "prior_month_week_day_combined",
 "development_fraction": 0.7,
 "engine": "lab",
 "equal_tolerance_pips": 5,
 "execution_type": "derived_financial_reconstruction_from_immutable_trade_records",
 "family": "gold_liquidity_trading_v3",
 "history_bars": 400000,
 "max_breakout_pips": 500,
 "max_hold_bars": 96,
 "name": "XAUUSD Liquidity v3 ? USD reconstruction, no pyramiding",
 "pip_size_usd": 0.1,
 "point_usd": 0.01,
 "preregistration_locked_at": "2026-12-05T12:41:40.188579+00:00",
 "purge_hours": 48,
 "pyramid_enabled": false,
 "pyramid_interval_pips": 100,
 "pyramid_start_pips": 500,
 "recovery_depths": [
  0
 ],
 "recovery_distance_pips": 1000,
 "recovery_expiry_hours": 24,
 "recovery_targets_pips": [
  500,
  1000
 ],
 "recovery_variants": [
  "none"
 ],
 "risk_per_trade_usd": [
  10,
  25,
  50,
  100
 ],
 "seed": 20261205,
 "selected_recovery_variants": [
  "none"
 ],
 "source_run_id": "lab_XAUUSD_liquidity_trading_v3_20261205_124140_525d30",
 "stop_pips": 500,
 "sweep_windows": [
  3,
  5
 ],
 "target_pips": [
  500,
  1000,
  1500
 ]
}
```

## Comparison (headline configurations, OOS exploratory)

| Experiment | Events (all) | Events (OOS) | OOS exp (R) | OOS PF | OOS maxDD (R) | Cost sensitivity Δ | Evidence |
|---|---|---|---|---|---|---|---|
| Sweep reversal / TP 500 / all source primary categories (includes controls) | 22688 | 6765 | -0.012 | 0.968 | 45.931 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Sweep reversal / TP 1000 / all source primary categories (includes controls) | 22688 | 6765 | 0.028 | 1.070 | 79.014 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Sweep reversal / TP 1500 / all source primary categories (includes controls) | 22688 | 6765 | 0.020 | 1.050 | 101.631 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Breakout continuation / TP 500 / all source primary categories (includes controls) | 22688 | 6765 | -0.002 | 0.996 | 39.940 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Breakout continuation / TP 1000 / all source primary categories (includes controls) | 22688 | 6765 | 0.036 | 1.092 | 106.663 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Breakout continuation / TP 1500 / all source primary categories (includes controls) | 22688 | 6765 | 0.025 | 1.064 | 122.612 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| 3-bar switch / TP 500 / all source primary categories (includes controls) | 22688 | 6765 | 0.044 | 1.124 | 18.259 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| 3-bar switch / TP 1000 / all source primary categories (includes controls) | 22688 | 6765 | 0.082 | 1.219 | 72.714 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| 3-bar switch / TP 1500 / all source primary categories (includes controls) | 22688 | 6765 | 0.070 | 1.186 | 89.357 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| 5-bar switch / TP 500 / all source primary categories (includes controls) | 22688 | 6765 | 0.051 | 1.145 | 18.259 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| 5-bar switch / TP 1000 / all source primary categories (includes controls) | 22688 | 6765 | 0.083 | 1.224 | 86.065 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| 5-bar switch / TP 1500 / all source primary categories (includes controls) | 22688 | 6765 | 0.074 | 1.198 | 100.542 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Trend breakout / TP 500 / all source primary categories (includes controls) | 22688 | 6765 | 0.057 | 1.163 | 77.009 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Trend breakout / TP 1000 / all source primary categories (includes controls) | 22688 | 6765 | 0.100 | 1.273 | 111.513 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Trend breakout / TP 1500 / all source primary categories (includes controls) | 22688 | 6765 | 0.088 | 1.235 | 110.502 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Trend-direction pullback / TP 500 / all source primary categories (includes controls) | 22688 | 6765 | 0.064 | 1.186 | 61.520 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Trend-direction pullback / TP 1000 / all source primary categories (includes controls) | 22688 | 6765 | 0.111 | 1.308 | 91.564 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |
| Trend-direction pullback / TP 1500 / all source primary categories (includes controls) | 22688 | 6765 | 0.100 | 1.270 | 90.650 | -0.007 | Exploratory; recorded spread plus assumed slippage only; commission/swap/margin unavailable |

## Methodology


*Research only — no orders were placed by this run.*

## Dollar reconstruction assumptions

- Source run: `lab_XAUUSD_liquidity_trading_v3_20261205_124140_525d30`; source result SHA-256 `49eef71de19808005396f620ec15ff9b6b241189b66ae6d42b9668f07edf2794`. Original run unchanged.
- Dataset: 400,000 XAUUSD M1 bid bars (2025-10-17T00:08:00+00:00 to 2026-12-04T21:43:00+00:00), fingerprint `b49520c5a4d75b2ff1b2cf1c9c430d0118a54f30bd86af788e22bd134904abf6`.
- Pip convention: $0.10 per pip; a 500-pip stop is $50 per gold unit and $50 risk corresponds to 1R. Risk sizing is applied per filled leg; no pyramid/recovery legs are present.
- Historical spread observations: median $0.15 and P90 $0.15 per price unit. Slippage assumed at 1 pip/fill (median case) or 2 pips/fill (P90 case).
- Commission and swap are excluded; broker contract size, volume constraints, and historical margin are unavailable. These are modeled spread/slippage outcomes, not complete net profitability or verified live performance.
- The historical source has monthly/weekly/daily, equal-high/low, confirmed-swing and control primary categories. It has no Asia/London/New York session-high/low experiments.
- Combined-level rows use the source primary-level attribution: each deduplicated event counts once, even if several levels broke simultaneously.

## Trend-pullback results ? monthly + weekly + daily, TP 1,000, no pyramiding

Recorded median spread + assumed 1 pip/fill. Dollar risk is per trade with a 500-pip stop.

| Risk | Trades | Wins / losses | Win rate | Gross profit | Gross losses | Modeled P&L | Expectancy | Max DD | PF | OOS P&L |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| $10 | 130 | 59 / 71 | 45.4% | $711.04 | -$564.23 | $137.72 | 0.1059R / $1.06 | -$68.67 | 1.242 | $45.38 |
| $100 | 130 | 59 / 71 | 45.4% | $7110.44 | -$5642.28 | $1377.16 | 0.1059R / $10.59 | -$686.72 | 1.242 | $453.82 |
| $25 | 130 | 59 / 71 | 45.4% | $1777.61 | -$1410.57 | $344.29 | 0.1059R / $2.65 | -$171.68 | 1.242 | $113.46 |
| $50 | 130 | 59 / 71 | 45.4% | $3555.22 | -$2821.14 | $688.58 | 0.1059R / $5.30 | -$343.36 | 1.242 | $226.91 |

## Level comparison ? Trend pullback, TP 1,000, $50 risk

| Level | Trades | Win rate | Gross P&L | Modeled P&L | OOS P&L | Max DD | PF |
|---|---:|---:|---:|---:|---:|---:|---:|
| Previous month high/low | 9 | 77.8% | $463.79 | $460.64 | $112.39 | -$50.35 | 5.574 |
| Previous week high/low | 17 | 35.3% | $25.12 | $19.17 | $81.66 | -$179.08 | 1.045 |
| Previous day high/low | 104 | 44.2% | $245.17 | $208.77 | $32.86 | -$333.60 | 1.090 |
| Equal highs/lows | 561 | 47.1% | $1814.77 | $1618.42 | $893.84 | -$1895.53 | 1.128 |
| Previous month + week + day | 130 | 45.4% | $734.08 | $688.58 | $226.91 | -$343.36 | 1.242 |
| Previous month + week + day + equal highs/lows | 691 | 46.7% | $2548.85 | $2307.00 | $1120.76 | -$1825.78 | 1.149 |

## Trend-pullback M/W/D combination by target, $50 risk

| Target | Trades | Modeled P&L | Expectancy (R) | Max DD | OOS P&L |
|---:|---:|---:|---:|---:|---:|
| 500 pips | 130 | $331.60 | 0.0510R | -$316.28 | $-2.66 |
| 1000 pips | 130 | $688.58 | 0.1059R | -$343.36 | $226.91 |
| 1500 pips | 130 | $915.29 | 0.1408R | -$352.45 | $276.14 |

## Capital scenarios ? M/W/D Trend pullback TP 1,000, $50 fixed-dollar risk

| Starting capital | Fixed-dollar P&L | Return | Max DD | Historical risk-buffer estimate | 1% fixed-fractional P&L | 2% fixed-fractional P&L |
|---:|---:|---:|---:|---:|---:|---:|
| $500 | $688.58 | 137.7% | -$343.36 | $443.71 | $69.09 | $137.21 |
| $1000 | $688.58 | 68.9% | -$343.36 | $443.71 | $138.19 | $274.43 |
| $2000 | $688.58 | 34.4% | -$343.36 | $443.71 | $276.37 | $548.85 |
| $5000 | $688.58 | 13.8% | -$343.36 | $443.71 | $690.93 | $1372.13 |

## Monthly and quarterly performance ? M/W/D Trend pullback TP 1,000, $50 risk

| Month | P&L | Cumulative P&L | Drawdown |
|---|---:|---:|---:|
| 2025-10 | $148.95 | $148.95 | -$0.00 |
| 2025-11 | $-28.38 | $120.57 | -$28.38 |
| 2025-12 | $208.06 | $328.63 | -$0.00 |
| 2026-01 | $-141.96 | $186.67 | -$141.96 |
| 2026-02 | $-95.91 | $90.76 | -$237.87 |
| 2026-03 | $199.73 | $290.49 | -$38.14 |
| 2026-04 | $-27.86 | $262.63 | -$66.00 |
| 2026-05 | $65.72 | $328.35 | -$0.28 |
| 2026-06 | $-75.03 | $253.32 | -$75.31 |
| 2026-07 | $-40.25 | $213.07 | -$115.56 |
| 2026-08 | $273.05 | $486.12 | -$0.00 |
| 2026-09 | $48.04 | $534.16 | -$0.00 |
| 2026-10 | $135.66 | $669.82 | -$0.00 |
| 2026-11 | $119.46 | $789.28 | -$0.00 |
| 2026-12 | $-100.70 | $688.58 | -$100.70 |

| Quarter | P&L | Cumulative P&L | Drawdown |
|---|---:|---:|---:|
| 2025Q4 | $328.63 | $328.63 | -$0.00 |
| 2026Q1 | $-38.14 | $290.49 | -$38.14 |
| 2026Q2 | $-37.17 | $253.32 | -$75.31 |
| 2026Q3 | $280.84 | $534.16 | -$0.00 |
| 2026Q4 | $154.42 | $688.58 | -$0.00 |

## Direction and ATR-regime robustness ? M/W/D Trend pullback TP 1,000, $50 risk

| Split | Trades | Win rate | Modeled P&L | OOS P&L | Max DD |
|---|---:|---:|---:|---:|---:|
| Long | 66 | 47.0% | $212.83 | $100.89 | -$419.98 |
| Short | 64 | 43.8% | $475.75 | $126.02 | -$204.76 |
| ATR: high (173 events) | 36 | 33.3% | $-308.93 | $-24.00 | -$443.17 |
| ATR: low (128 events) | 34 | 44.1% | $209.59 | $193.35 | -$342.63 |
| ATR: mid (164 events) | 40 | 55.0% | $459.29 | $57.56 | -$153.61 |
| ATR: unavailable_first_quarter (85 events) | 20 | 50.0% | $328.63 | $0.00 | -$176.21 |

## Selection discipline and confidence

- Development-ranked M/W/D-only candidate: `switch_3|tp1000|pyramid0|recoverynone|rt0|depth0`; $1353.72 in development at $50 risk. Holdout for this development-selected candidate: $161.93; it was not chosen using holdout data.
- The observed OOS-best M/W/D candidate was `trend_pullback|tp1500|pyramid0|recoverynone|rt0|depth0` (expectancy 0.1674R); it is reported descriptively and was not selected.
- For trend pullback TP 1,000 M/W/D at $50 risk, the weekly-block-bootstrap 95% expectancy interval after median modeled costs is [-0.0864, 0.3047]R after median modeled costs; it includes zero.
- Monthly-only results have just 9 trades in this configuration and should be treated as a tiny sample, not a robust winner.
- This remains a historical simulation. Session-only categories and the requested M/W/D + session combination are not yet evaluated.