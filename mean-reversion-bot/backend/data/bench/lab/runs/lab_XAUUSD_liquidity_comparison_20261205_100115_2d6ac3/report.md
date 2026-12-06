# XAUUSD important liquidity levels vs ordinary breakouts - 2026-12-05

**Experiment ID:** `lab_XAUUSD_liquidity_comparison_20261205_100115_2d6ac3`  
**Instrument:** XAUUSD  
**Status:** done  
**Dataset:** 2025-10-17T00:08:00+00:00 to 2026-12-04T21:43:00+00:00 (413.9 calendar days; 400,000 completed M1 bars)  
**Completed:** 2026-12-05T10:02:30.420961+00:00

## Executive summary

The descriptive event hit rate was 15.5% (2,181/14,032 observed qualifying level-breakouts), with Wilson 95% interval 15.0%–16.2%.
This is event frequency, not strategy win rate or profitability.

## Methodology

- **breakout:** First completed M1 bar whose high exceeds a high level or whose low falls below a low level.
- **confirmed swing:** M15 fractal pivot strictly exceeding/undercutting the previous and following 5/5 completed M15 bars; published only after the right-side confirmation bars close.
- **equal high low:** Two or more confirmed swing points on the same side within 5 pips ($0.50); price is fixed at the median of the first confirmed cluster and published at its second touch.
- **ordinary control:** Break of the previous completed UTC hourly high/low, excluding levels within 5 pips ($0.50) of an active significant level at breakout time.
- **overlap:** One observation per reference level. A single M1 breakout can therefore appear in multiple important-level categories; those observations are marked and weekly block resampling preserves temporal clusters. Control events are filtered to avoid active-level confluence.
- **pip conversion:** 1 XAUUSD pip = $0.10; all levels use the broker's quoted USD price.
- **price basis:** Completed MT5 M1 bid OHLC. Intrabar barrier order is ambiguous when both a new extreme and reversal barrier occur in one M1 bar.
- **prior day:** The completed immediately preceding UTC calendar-day high or low, available at the first bar of the next observed day.
- **prior month:** The completed immediately preceding UTC calendar-month high or low, available at the first bar of the next observed month.
- **prior week:** The completed immediately preceding ISO week high or low, available at the first bar of the next observed week.
- **qualification:** The breakout-bar extreme must be no more than 500 pips ($50.00) beyond the level.
- **reversal:** An opposite move of 1000 pips ($100.00) from the running post-breakout extreme, before extension exceeds the breakout cap.
- **time horizon:** 24 elapsed hours; probability charts additionally report [1, 4, 12, 24] hours.

## Dataset coverage and quality

- Source: persistent local XAUUSD M1 cache (updated from connected MT5 when needed).
- Fingerprint: `b49520c5a4d75b2ff1b2cf1c9c430d0118a54f30bd86af788e22bd134904abf6`.
- Unique bars: 400,000; duplicate timestamps: 0; malformed OHLC rows: 0.

## Breakout categories

| Category | Qualifying breakouts | Observed | Reversals | Hit rate | Wilson 95% CI | Median time to reversal (min) |
|---|---:|---:|---:|---:|---:|---:|
| Previous day high/low | 648 | 647 | 88 | 13.6% | 11.2%–16.5% | 790.500 |
| Previous week high/low | 99 | 99 | 12 | 12.1% | 7.1%–20.0% | 799.000 |
| Previous month high/low | 18 | 18 | 0 | 0.0% | 0.0%–17.6% | — |
| Confirmed swing high/low | 3129 | 3122 | 483 | 15.5% | 14.2%–16.8% | 777.000 |
| Equal highs/lows | 744 | 744 | 114 | 15.3% | 12.9%–18.1% | 782.500 |
| Ordinary hourly breakout (control) | 9409 | 9402 | 1484 | 15.8% | 15.1%–16.5% | 766.500 |

## Comparisons with ordinary breakout control

| Category | Difference (pp) | Weekly-block 95% CI (pp) | Relative risk | Odds ratio | Bootstrap p | Holm p | Fisher p (secondary) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Previous day high/low | -2.18 | -6.36–+1.94 | 0.865 | 0.844 | 0.322 | 1.000 | 0.146 |
| Previous week high/low | -3.66 | -11.33–+3.89 | 0.792 | 0.762 | 0.368 | 1.000 | 0.404 |
| Previous month high/low | -15.78 | -19.91–-11.72 | 0.167 | 0.144 | 0.002 | 0.010 | 0.097 |
| Confirmed swing high/low | -0.31 | -1.95–+1.38 | 0.981 | 0.977 | 0.651 | 1.000 | 0.691 |
| Equal highs/lows | -0.46 | -3.29–+2.26 | 0.973 | 0.969 | 0.733 | 1.000 | 0.794 |

## Development and out-of-sample

- Chronological split: 2026-08-02T17:38:30+00:00 (70% development by calendar time).
- Purged events around the boundary: 96; purge width: 48 hours.

| Category | Development hit rate (n) | OOS hit rate (n) |
|---|---:|---:|
| Previous day high/low | 14.2% (445) | 12.6% (198) |
| Previous week high/low | 14.3% (63) | 8.3% (36) |
| Previous month high/low | 0.0% (9) | 0.0% (9) |
| Confirmed swing high/low | 15.6% (2181) | 15.3% (918) |
| Equal highs/lows | 15.8% (488) | 14.3% (251) |
| Ordinary hourly breakout (control) | 16.7% (6478) | 13.8% (2860) |

## Sensitivity analysis

- **1000-pip reversal:** Confirmed swing high/low 15.5% (483/3122); Equal highs/lows 15.3% (114/744); Ordinary hourly breakout (control) 15.8% (1484/9402); Previous day high/low 13.6% (88/647); Previous month high/low 0.0% (0/18); Previous week high/low 12.1% (12/99)
- **1250-pip reversal:** Confirmed swing high/low 8.5% (265/3122); Equal highs/lows 7.9% (59/744); Ordinary hourly breakout (control) 9.6% (905/9400); Previous day high/low 6.5% (42/647); Previous month high/low 0.0% (0/18); Previous week high/low 6.1% (6/99)
- **1500-pip reversal:** Confirmed swing high/low 4.8% (151/3122); Equal highs/lows 4.4% (33/744); Ordinary hourly breakout (control) 5.8% (545/9400); Previous day high/low 3.9% (25/647); Previous month high/low 0.0% (0/18); Previous week high/low 4.0% (4/99)
- **500-pip reversal:** Confirmed swing high/low 50.9% (1590/3122); Equal highs/lows 50.0% (372/744); Ordinary hourly breakout (control) 50.9% (4784/9402); Previous day high/low 50.1% (324/647); Previous month high/low 27.8% (5/18); Previous week high/low 46.5% (46/99)
- **750-pip reversal:** Confirmed swing high/low 28.9% (902/3122); Equal highs/lows 27.3% (203/744); Ordinary hourly breakout (control) 28.5% (2679/9402); Previous day high/low 27.8% (180/647); Previous month high/low 11.1% (2/18); Previous week high/low 25.3% (25/99)

### Historical quarters

| Quarter | Breakouts | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| 2025-Q4 | 2427 | 209 | 8.6% | 7.6%–9.8% |
| 2026-Q1 | 3012 | 664 | 22.0% | 20.6%–23.6% |
| 2026-Q2 | 3107 | 570 | 18.3% | 17.0%–19.7% |
| 2026-Q3 | 3253 | 443 | 13.6% | 12.5%–14.8% |
| 2026-Q4 | 2248 | 295 | 13.2% | 11.9%–14.7% |

## Individual predictive variables

### Breakout Displacement Pips
Initial extension from the level on the first M1 breakout bar.

| Group | Observed | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| 0-100 | 13479 | 2071 | 15.4% | 14.8%–16.0% |
| 100-250 | 474 | 102 | 21.5% | 18.1%–25.4% |
| 250-500 | 79 | 8 | 10.1% | 5.2%–18.7% |

### H1 Trend
Completed H1 close versus causal 20-hour EMA (±0.1% dead-band).

| Group | Observed | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| down | 6080 | 1004 | 16.5% | 15.6%–17.5% |
| flat | 2092 | 350 | 16.7% | 15.2%–18.4% |
| up | 5836 | 822 | 14.1% | 13.2%–15.0% |

### Lagged M15 Atr Usd
Trailing M15 ATR(14), available at breakout; cut points estimated from development sample.

| Group | Observed | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| high_atr | 3860 | 826 | 21.4% | 20.1%–22.7% |
| low_atr | 5322 | 612 | 11.5% | 10.7%–12.4% |
| mid_atr | 4848 | 742 | 15.3% | 14.3%–16.3% |

### Lagged M15 Realized Volatility
Trailing 14-completed-M15-close return standard deviation; cut points estimated from development sample.

| Group | Observed | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| high_volatility | 4181 | 824 | 19.7% | 18.5%–20.9% |
| low_volatility | 4839 | 598 | 12.4% | 11.5%–13.3% |
| mid_volatility | 5009 | 757 | 15.1% | 14.1%–16.1% |

### Prior Day Position
Breakout-bar close relative to latest available prior-day high/low.

| Group | Observed | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| above_range | 3133 | 398 | 12.7% | 11.6%–13.9% |
| below_range | 3192 | 521 | 16.3% | 15.1%–17.6% |
| inside_range | 7681 | 1257 | 16.4% | 15.6%–17.2% |

### Prior Month Position
Breakout-bar close relative to latest available prior-month high/low.

| Group | Observed | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| above_range | 2269 | 303 | 13.4% | 12.0%–14.8% |
| below_range | 2023 | 370 | 18.3% | 16.7%–20.0% |
| inside_range | 9283 | 1387 | 14.9% | 14.2%–15.7% |

### Prior Week Position
Breakout-bar close relative to latest available prior-week high/low.

| Group | Observed | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| above_range | 2281 | 310 | 13.6% | 12.2%–15.1% |
| below_range | 2376 | 487 | 20.5% | 18.9%–22.2% |
| inside_range | 9347 | 1378 | 14.7% | 14.0%–15.5% |

### Relative Tick Volume 60M
Breakout-bar MT5 tick_volume divided by trailing 60-bar median; activity proxy, not exchange volume.

| Group | Observed | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| 0.5-1x | 2146 | 346 | 16.1% | 14.6%–17.7% |
| 1-2x | 9618 | 1498 | 15.6% | 14.9%–16.3% |
| <0.5x | 73 | 9 | 12.3% | 6.6%–21.8% |
| >=2x | 2195 | 328 | 14.9% | 13.5%–16.5% |

### Session Utc
Asia 00:00–08:00, London 08:00–16:00, New York 16:00–24:00 UTC.

| Group | Observed | Reversals | Hit rate | Wilson 95% CI |
|---|---:|---:|---:|---:|
| asia | 4977 | 795 | 16.0% | 15.0%–17.0% |
| london | 5525 | 810 | 14.7% | 13.8%–15.6% |
| new_york | 3530 | 576 | 16.3% | 15.1%–17.6% |

## Limitations

- Level-breakout observations can overlap; per-category sample sizes are not mutually exclusive and weekly blocks address only some dependence.
- The hourly-range control is an operational ordinary-location proxy, not a randomized or perfectly matched counterfactual.
- Equal highs/lows are defined from confirmed M15 swing pivots and a five-pip default tolerance; other tolerances may change results.
- M1 OHLC cannot determine the sequence of barriers reached within one minute; such events are marked ambiguous and are not counted as hits.
- MT5 tick_volume is a tick-activity proxy, not centralized exchange volume.
- M1 bid OHLC is not tick replay. Spread, slippage, commissions, fills, stop placement, position sizing, and strategy returns are not modeled.
- Wilson intervals and Fisher tests treat observations as independent; the weekly moving-block bootstrap is the time-cluster-aware comparison, but overlapping level events can still limit inference.
- No multivariable predictive model is fit; individual variables are exploratory and require untouched prospective validation.

## Conclusions

**Answer:** The sample does not show a statistically supported increase in 1,000-pip reversal probability for important liquidity levels versus ordinary breakouts.
The highest observed important-level category was **Confirmed swing high/low** (15.5%, 483/3122) versus ordinary breakouts at 15.8%; its absolute difference was -0.31 pp (weekly-block 95% CI -1.95–+1.38 pp; Holm-adjusted p=1.000).
No positive liquidity-category difference passed the Holm-adjusted 5% threshold.
Negative differences passing Holm adjustment: Previous month high/low (-15.78 pp, adjusted p=0.010). The previous-month sample is sparse, so this is not evidence of a usable trading edge.
On the chronological holdout, Confirmed swing high/low recorded 15.3% (140/918) versus control 13.8%; in development the same category was 15.6% versus 16.7%. The direction changed across the split, so this is not consistent out-of-sample confirmation.
These are conditional event frequencies, not trading win rates, alpha, or profitability. No entry/exit strategy, execution assumptions, or economic return was tested.

## Recommended next experiment

Pre-register one liquidity category and its breakout filter, define a tradable entry/stop/exit model with realistic bid/ask and costs, and evaluate it on a later untouched period. Increase the independent time-block sample before treating any category difference as predictive.

**Report:** `data/bench/lab/runs/lab_XAUUSD_liquidity_comparison_20261205_100115_2d6ac3/report.md`  
**Structured result:** `data/bench/lab/runs/lab_XAUUSD_liquidity_comparison_20261205_100115_2d6ac3/results.json`  
**Event records:** `data/bench/lab/runs/lab_XAUUSD_liquidity_comparison_20261205_100115_2d6ac3/events.jsonl.gz` (14,089 records)  
**Execution log:** `data/bench/lab/runs/lab_XAUUSD_liquidity_comparison_20261205_100115_2d6ac3/execution.log`
