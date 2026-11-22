# GER40 Asian Breakout — Market Regime & Concentration Audit (P7)

Base commit for this pass: `a6940c6f`. Research-only: no orders, no `order_send`, no runner activation. The committed study, its classifications, baseline, extension cohort and cost scenarios are **unchanged**; this audit only ADDS regime/concentration evidence (`asian_regime_audit.json`, this report) and a temporary rebuild cache placed under `ger40_asian/cache_extension/` (recreated on demand, identical approach to `asian_extension_audit.json`).

Pre-declared definitions (fixed before any outcome was inspected): H1 24-bar momentum vs 0.5x H1-ATR(14); volatility = breakout-time M5-ATR(14) percentile against the expanding distribution of PRIOR days' breakout ATRs; terciles (1/3, 2/3); previous-day direction threshold 0.25x M5-ATR; tercile features need >= 10 prior days, below that they are `insufficient_history`; metrics need >= 8 events, below that **no conclusion is drawn**; bootstrap 20k draws (seed 42). All features use only pre-breakout information; nothing feeds back into the committed classifications.

Sample: 63 classified breakout events over 65 event days (committed 90k M1 window); Strategy B triggers on 57 of them (57 events x 3 target multiples = 171 trade rows; every statistic below is computed at the EVENT level for ONE multiple at a time).

## 1. Regime distribution of the 63 classified events

| feature | counts |
|---|---|
| h1_regime | {'bullish': 28, 'bearish': 30, 'neutral': 5} |
| vol_regime | {'insufficient_history': 10, 'low': 5, 'high': 33, 'medium': 15} |
| width_regime | {'insufficient_history': 10, 'medium': 21, 'narrow': 14, 'wide': 18} |
| prevday_dir | {'bullish': 32, 'bearish': 27, 'neutral': 4} |
| prevday_range | {'insufficient_history': 10, 'narrow': 15, 'wide': 19, 'medium': 19} |
| weekday | {'Mon': 13, 'Tue': 13, 'Wed': 11, 'Thu': 13, 'Fri': 13} |

## 2. Strategy B reversal performance by regime (S2 snapshot costs)

`n_ev` = independent breakout events in the group; `rev` = reversal triggers; `freq` = reversal frequency (Wilson CI95). exp = expectancy R, pf = profit factor, wr = win rate (Wilson CI95), dd = max drawdown R, boot = bootstrap CI95 of expectancy, S7 = expectancy under the pessimistic all-in scenario. Groups flagged INSUFFICIENT carry no conclusion.

### h1_regime

| group | n_ev | rev | freq [CI95] | exp @1R (pf) | exp @1.5R (pf) | exp @2R (pf) | dd @2R | boot @2R | S7 @2R |
|---|---|---|---|---|---|---|---|---|---|
| bullish | 28 | 25 | +0.893 [+0.73, +0.96] | +0.277 (+2.12) | +0.270 (+1.94) | +0.394 (+2.37) | +2.31 | [-0.03, +0.82] | +0.290 |
| bearish | 30 | 28 | +0.933 [+0.79, +0.98] | -0.171 (+0.63) | -0.117 (+0.75) | -0.061 (+0.87) | +5.43 | [-0.44, +0.35] | -0.136 |
| neutral | 5 | 4 | +0.800 | — | — | — | — | — | **INSUFFICIENT** |

### vol_regime

| group | n_ev | rev | freq [CI95] | exp @1R (pf) | exp @1.5R (pf) | exp @2R (pf) | dd @2R | boot @2R | S7 @2R |
|---|---|---|---|---|---|---|---|---|---|
| low | 5 | 5 | +1.000 | — | — | — | — | — | **INSUFFICIENT** |
| medium | 15 | 12 | +0.800 [+0.55, +0.93] | +0.214 (+1.83) | +0.328 (+2.03) | +0.578 (+2.82) | +1.55 | [-0.12, +1.26] | +0.449 |
| high | 33 | 30 | +0.909 [+0.76, +0.97] | +0.036 (+1.10) | +0.106 (+1.29) | +0.131 (+1.34) | +4.07 | [-0.23, +0.52] | +0.046 |

### width_regime

| group | n_ev | rev | freq [CI95] | exp @1R (pf) | exp @1.5R (pf) | exp @2R (pf) | dd @2R | boot @2R | S7 @2R |
|---|---|---|---|---|---|---|---|---|---|
| narrow | 14 | 13 | +0.929 [+0.69, +0.99] | +0.383 (+3.44) | +0.430 (+3.03) | +0.479 (+2.94) | +0.84 | [-0.11, +1.09] | +0.371 |
| medium | 21 | 19 | +0.905 [+0.71, +0.97] | +0.008 (+1.02) | +0.111 (+1.30) | +0.195 (+1.53) | +4.45 | [-0.27, +0.70] | +0.106 |
| wide | 18 | 15 | +0.833 [+0.61, +0.94] | -0.086 (+0.80) | -0.170 (+0.64) | -0.070 (+0.85) | +2.59 | [-0.55, +0.47] | -0.164 |

### prevday_dir

| group | n_ev | rev | freq [CI95] | exp @1R (pf) | exp @1.5R (pf) | exp @2R (pf) | dd @2R | boot @2R | S7 @2R |
|---|---|---|---|---|---|---|---|---|---|
| bullish | 32 | 30 | +0.938 [+0.80, +0.98] | +0.200 (+1.76) | +0.311 (+2.14) | +0.385 (+2.34) | +2.30 | [-0.00, +0.78] | +0.268 |
| bearish | 27 | 24 | +0.889 [+0.72, +0.96] | -0.207 (+0.59) | -0.201 (+0.63) | -0.157 (+0.71) | +6.43 | [-0.55, +0.29] | -0.228 |
| neutral | 4 | 3 | +0.750 | — | — | — | — | — | **INSUFFICIENT** |

### prevday_range

| group | n_ev | rev | freq [CI95] | exp @1R (pf) | exp @1.5R (pf) | exp @2R (pf) | dd @2R | boot @2R | S7 @2R |
|---|---|---|---|---|---|---|---|---|---|
| narrow | 15 | 13 | +0.867 [+0.62, +0.96] | -0.009 (+0.97) | -0.012 (+0.97) | +0.103 (+1.28) | +2.91 | [-0.42, +0.69] | +0.013 |
| medium | 19 | 18 | +0.947 [+0.75, +0.99] | +0.060 (+1.16) | +0.144 (+1.36) | +0.207 (+1.49) | +2.79 | [-0.32, +0.76] | +0.112 |
| wide | 19 | 16 | +0.842 [+0.62, +0.94] | +0.180 (+1.69) | +0.170 (+1.55) | +0.238 (+1.77) | +2.46 | [-0.24, +0.76] | +0.137 |
| insufficient_history | 10 | 10 | +1.000 [+0.72, 1] | -0.021 (+0.95) | +0.133 (+1.30) | +0.139 (+1.31) | +3.78 | [-0.55, +0.87] | +0.031 |

### weekday

| group | n_ev | rev | freq [CI95] | exp @1R (pf) | exp @1.5R (pf) | exp @2R (pf) | dd @2R | boot @2R | S7 @2R |
|---|---|---|---|---|---|---|---|---|---|
| Mon | 13 | 12 | +0.923 [+0.67, +0.99] | +0.021 (+1.06) | +0.271 (+1.72) | +0.208 (+1.50) | +1.96 | [-0.42, +0.88] | +0.065 |
| Tue | 13 | 11 | +0.846 [+0.58, +0.96] | +0.216 (+1.97) | +0.259 (+2.16) | +0.395 (+2.77) | +0.89 | [-0.19, +1.03] | +0.321 |
| Wed | 11 | 10 | +0.909 [+0.62, +0.98] | +0.430 (+3.46) | +0.568 (+3.31) | +0.673 (+3.68) | +1.66 | [-0.09, +1.39] | +0.549 |
| Thu | 13 | 12 | +0.923 [+0.67, +0.99] | -0.065 (+0.85) | -0.221 (+0.54) | -0.138 (+0.71) | +5.79 | [-0.62, +0.46] | -0.213 |
| Fri | 13 | 12 | +0.923 [+0.67, +0.99] | -0.211 (+0.57) | -0.220 (+0.56) | -0.137 (+0.72) | +3.23 | [-0.64, +0.47] | -0.214 |

Full per-regime cost sensitivity for all seven scenarios (S1..S7) and all target multiples is in `asian_regime_audit.json` → `regime_performance.<feature>.<group>.B_x<mult>_cost_scenarios`.

## 3. Concentration (event level, per target multiple)

### B @ 1.0R — baseline: exp +0.064, pf +1.18, dd +4.46 (n=57)

| removal | expectancy R | profit factor | dates removed |
|---|---|---|---|
| top-1 | +0.048 | +1.134 | 2026-10-01 |
| top-3 | +0.015 | +1.039 | 2026-10-01, 2026-09-22, 2026-10-21 |
| top-5 | -0.021 | +0.946 | 2026-10-01, 2026-09-22, 2026-10-21, 2026-11-10, 2026-10-20 |

Profit shares — of total net profit: top-1 0.263, top-3 0.784, top-5 1.295; of gross wins: top-1 0.041, top-3 0.121, top-5 0.2.

### B @ 1.5R — baseline: exp +0.114, pf +1.30, dd +4.92 (n=57)

| removal | expectancy R | profit factor | dates removed |
|---|---|---|---|
| top-1 | +0.090 | +1.238 | 2026-10-21 |
| top-3 | +0.041 | +1.104 | 2026-10-21, 2026-10-20, 2026-09-28 |
| top-5 | -0.011 | +0.973 | 2026-10-21, 2026-10-20, 2026-09-28, 2026-11-19, 2026-09-02 |

Profit shares — of total net profit: top-1 0.222, top-3 0.658, top-5 1.088; of gross wins: top-1 0.052, top-3 0.154, top-5 0.255.

### B @ 2.0R — baseline: exp +0.180, pf +1.47, dd +5.37 (n=57)

| removal | expectancy R | profit factor | dates removed |
|---|---|---|---|
| top-1 | +0.149 | +1.384 | 2026-10-21 |
| top-3 | +0.084 | +1.208 | 2026-10-21, 2026-10-20, 2026-11-19 |
| top-5 | +0.015 | +1.036 | 2026-10-21, 2026-10-20, 2026-11-19, 2026-09-04, 2026-11-02 |

Profit shares — of total net profit: top-1 0.189, top-3 0.561, top-5 0.923; of gross wins: top-1 0.061, top-3 0.18, top-5 0.296.

Largest B@2R winners with their regimes: 2026-10-21 (+1.94R, H1=bullish, width=wide, Wed); 2026-10-20 (+1.93R, H1=bearish, width=narrow, Tue); 2026-11-19 (+1.90R, H1=bearish, width=medium, Thu); 2026-09-04 (+1.87R, H1=bullish, width=insufficient_history, Fri); 2026-11-02 (+1.85R, H1=bearish, width=medium, Mon).

### Losing-trade clustering

Loss rates by regime at 2R (chi-square across groups; all p-values non-significant — small counts, indicative only):

| feature | loss rates | chi2 p |
|---|---|---|
| h1_regime | bullish 0.44, bearish 0.643, neutral 0.5 | 0.6021 |
| vol_regime | low 0.8, medium 0.417, high 0.533 | 0.6169 |
| width_regime | narrow 0.385, medium 0.526, wide 0.667 | 0.5966 |
| prevday_dir | bullish 0.433, bearish 0.75, neutral 0.0 | 0.1236 |
| prevday_range | narrow 0.538, medium 0.556, wide 0.5, insufficient_history 0.6 | 0.9894 |
| weekday | Mon 0.5, Tue 0.364, Wed 0.4, Thu 0.75, Fri 0.667 | 0.6716 |

Runs test on the chronological B@2R win/loss sequence: 26W/31L, 26 observed runs vs 29.28 expected, z = -0.884, p = 0.3768 — no serial clustering of losses in time.

## 4. Chronological robustness

| sample | event days | B events | exp @1R (pf) | exp @1.5R (pf) | exp @2R (pf) |
|---|---|---|---|---|---|
| development | 32 | 30 | +0.158 (+1.51, n=30) | +0.131 (+1.37, n=30) | +0.107 (+1.29, n=30) |
| validation | 16 | 12 | -0.031 (+0.91, n=12) | +0.136 (+1.41, n=12) | +0.302 (+1.91, n=12) |
| out_of_sample | 17 | 15 | -0.049 (+0.89, n=15) | +0.062 (+1.14, n=15) | +0.228 (+1.51, n=15) |
| extension_prior_period | 7 | 7 | -0.183 (+0.56, n=7) | -0.040 (+0.90, n=7) | +0.103 (+1.25, n=7) |

The extension cohort is scored separately with frozen defaults and is **not** merged into OOS; its per-statistics reproduce `asian_extension_audit.json` exactly (expectancy +0.103 R @2R|S2, n=7, cross-checked in `chronological_robustness.extension_prior_period._crosscheck_vs_extension_audit`). H1 regimes are interleaved in every committed split (dev 13 bull / 15 bear, validation 7 / 7, OOS 8 / 8), so the bull/bear split below is not a chronology artifact. Split x regime (B@2R): dev bull n=13 +0.398 (pf 2.49) vs dev bear n=14 −0.339 (pf 0.33); validation bull n=5 +0.690 vs bear n=6 +0.137; OOS bull n=7 +0.175 vs bear n=8 +0.275 — the bearish deficit is concentrated in the development sub-period and not reproduced in val/OOS at these tiny cell sizes.

## 5. Data quality

- M1_full (100000 bars): duplicated timestamps = 0; sorted/monotonic = True; the committed 90k M1 window is an exact byte-level tail of the paged array = True.
- Paging: the paged batch (100k-bar depth) is strictly older and contiguous with the ladder page — seam gap 1 min (expected 1), overlap bars 0, seam 2026-08-21 14:26:00+00:00 -> 2026-08-21 14:27:00+00:00. No overlapping or missing sections.
- Session alignment, extension days (paged Aug 12–21): every usable day carries 478–480 Asian-window candles with max intra-window gap 1 min; all reach the 17:30 horizon; day 2026-08-12 starts mid-session (0 Asian candles) and is excluded by the committed `min_range_candles` gate — an explicit boundary exclusion, not a silent inclusion.
- No incomplete trading days are silently included: the only Berlin days failing the Asian gate in the full cache are the partial first day 2026-08-12 and Sunday 2026-10-25; every classified day reaches the 17:30 horizon.
- Known small holes: three isolated 4-minute gaps (2026-09-04 12:41, 2026-10-15 02:48, 2026-11-20 21:32 Berlin) — each far below the 15-min Asian gate. Caveat: the 2026-09-04 midday hole lies inside that day's trade window (a top-5 winner at 1R/2R); a stop/target touch inside the 3 missing minutes would have been undetectable (unresolvable with this feed, flagged rather than repaired — no interpolation).
- Overall data-quality pass flag: **True** (8 extension days checked, alignment table in JSON).

## 6. Final verdict

**1. Is the reversal result distributed across market regimes?** Reversal FREQUENCY is highly uniform — B triggers on ~0.83–0.95 of breakout days in every regime group. Reversal PROFITABILITY is not: the positive tilt lives in bullish H1 days (+0.394 R @2R, PF 2.37) and narrow-range days (+0.479 R, PF 2.94), while bearish H1 days (−0.061 R, PF 0.87), wide-range days (−0.070 R, PF 0.85) and high-volatility-percentile days (+0.131 R, PF 1.34) carry at best nothing and at worst a loss. The edge is conditional on regime, not broadly distributed.

**2. Is profitability concentrated in a few large winners?** Substantially yes at the net level: the top-5 B@2R winners deliver 0.923 of total net profit (29.6% of gross wins); removing them drops expectancy from +0.180 to +0.015 R and PF to 1.036. At 1R and 1.5R removing the top-5 pushes expectancy negative (−0.021 / −0.011). No single trade is decisive (top-1 removal keeps +0.149 R @2R), but five events out of 57 essentially are the strategy at 2R.

**3. Does it behave consistently in bullish and bearish environments?** No. Within every committed split the bullish-regime cell is profitable (dev +0.398, val +0.690, OOS +0.175 @2R) while the bearish cell flips sign only in the development sub-period (dev −0.339, val +0.137, OOS +0.275); with 5–14 events per cell none of these cells is individually significant, so the honest reading is: consistently positive in bullish H1 conditions, unproven-to-negative in bearish ones, and the bearish damage is concentrated in the earliest sub-period.

**4. Which conditions are associated with failure?** Elevation of loss rate and negative expectancy is associated with: 24h H1 momentum bearish (dev sub-period; loss rate 0.64 vs 0.44 overall), previous trading day bearish (loss rate 0.75, @2R exp −0.157, chi2 p=0.12 — the largest, though still non-significant, regime deviation), Asian range in the wide tercile (@2R exp −0.070, PF 0.85), Thursday (−0.138) and Friday (−0.137). Sample sizes are far too small to promote any of these into a tradeable filter, and doing so would be in-sample subsetting on 63 events.

**5. Is the evidence strong enough to proceed to paper-trading research?** No — not for Strategy B as specified. The positive tilt fails both robustness tests this audit was designed to apply: it is regime-conditional rather than distributed, and it is concentrated in five events at the net level; costs remain unverified (all scenarios stay execution-ineligible per the committed audit); the prior-period extension cohort (n=7) is directional-only. A paper-trading leg is not justified by the current evidence for the all-weather strategy. The only defensible next research increment is passive observation to (a) verify costs and (b) enlarge the sample — not confirmation of an edge, and no new strategy or gate change is made here.
