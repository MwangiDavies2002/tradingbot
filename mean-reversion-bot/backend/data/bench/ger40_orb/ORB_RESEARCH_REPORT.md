# GER40 Opening Range Breakout - Five Separate Strategy Experiments

Base commit `ba4a0900`. Isolated ORB research family - the Asian-breakout study, Strategy B baseline, regime audit, extension cohort and price-action audit are untouched. Research-only: no orders, no runner activation, no eligibility promotion (costs unverified).

## 1. Pre-declared design

| item | value |
|---|---|
| Symbol / server | Germany 40, Deriv-Demo (point 0.01, tick 0.01) |
| Timezone | Europe/Berlin, DST handled by tz-aware conversion |
| Opening range | 09:00-09:15 Berlin (PRIMARY); 09:00-09:05, 09:00-09:30, 08:00-08:15 SECONDARY |
| Operating window | OR end to 12:00 Berlin; EOD evaluation 17:30 Berlin |
| Breakout | first M1 close beyond buffered OR boundary (buffer 2 ticks = 0.02 idx; dev-only sensitivity 0/2/5) |
| Entry | next M1 open, market fill |
| Stop | broken boundary +/-2 ticks; reversals beyond the sweep extreme; S3-A beyond rejection wick |
| Targets | fixed 1R / 1.5R / 2R, reported separately (never chosen retrospectively) |
| Trades/day | max 1 per experiment-variant; no opposite re-entry in S1 |
| Risk unit | 1R = abs(entry - stop); identical across all five experiments |
| Splits | chronological 50/25/25 by day (dev/val/OOS), shared date-to-cohort map |
| Costs | half-spread + 1-tick slippage per fill, entry AND exit; spreads 0/2.5/8.8/12.0/15.0 pts; commission UNVERIFIED |

## 2. Data quality (section 10)

- Source: ger40_asian/cache M1_full/M5 npy candles, symbol 'Germany 40', server Deriv-Demo - identical data to the Asian-breakout study family; read-only reuse, no re-download.
- 100,000 unique M1 bars (0 duplicate timestamps removed), 72/74 days pass the primary OR gates.
- Candles per day distribution: {'58': 1, '735': 1, '1318': 1, '1320': 1, '1377': 3, '1378': 11, '1380': 56} (a full day is ~1380 candles = 23 h).
- Days with any intraday gap > 1 min: 7. 2026-09-04: max gap 4.0 min, resumes 2026-09-04 14:45:00+02:00 Berlin; 2026-10-15: max gap 4.0 min, resumes 2026-10-15 04:52:00+02:00 Berlin; 2026-10-26: max gap 61.0 min, resumes 2026-10-26 23:00:00+01:00 Berlin; 2026-10-27: max gap 61.0 min, resumes 2026-10-27 23:00:00+01:00 Berlin; 2026-10-28: max gap 61.0 min, resumes 2026-10-28 23:00:00+01:00 Berlin; 2026-10-29: max gap 61.0 min, resumes 2026-10-29 23:00:00+01:00 Berlin; 2026-11-20: max gap 4.0 min, resumes 2026-11-20 22:32:00+01:00 Berlin. Every session also omits the late-evening broker maintenance hour around 23:00 Berlin: on most dates it falls exactly on the date-group boundary (22:59 -> next-day 00:00 Berlin, so it does not appear as an intra-day gap), and on 2026-10-26..29 it fell at 22:00-23:00 Berlin inside the day (the 61-minute gaps above) - benign either way: it lies after the 17:30 Berlin EOD evaluation and far outside the 09:00-12:00 operating window. The isolated 4-minute gaps (incl. 2026-09-04) are handled below; full per-day detail is in the JSON.
- **2026-09-04 gap:** 4-minute M1 gap after label-UTC 12:41 on 2026-09-04 = 14:41 Berlin (CEST). It lies AFTER the 09:15-12:00 operating window, so OR construction and breakout detection are unaffected; only exit-path monitoring (stop/target checks during 14:41-14:45) for trades holding through that time could be affected. No interpolation applied (forbidden); conservative exclusion sensitivity reported per variant.
- DST/session alignment: {'7': 52, '8': 20} - 7 = CEST (before the 2026-10-25 transition), 8 = CET (after) - both offsets appear, confirming DST-correct session alignment; no day sits outside these two.
- No missing price is interpolated anywhere; incomplete days are gate-excluded (JSON lists them).
- Volume caveat: MT5 tick volume is NOT exchange-traded volume; all volume-profile and VWAP results are proxies built from broker tick volume.

## 3. Accounting reconciliation

| experiment | independent events | pooled rows | rows per target | inflation factor |
|---|---:|---:|---|---:|
| S1_baseline | 71 | 213 | {'1.0': 71, '1.5': 71, '2.0': 71} | 3.0 |
| S2_liquidity_continuation | 27 | 81 | {'1.0': 27, '1.5': 27, '2.0': 27} | 3.0 |
| S2_liquidity_reversal | 63 | 189 | {'1.0': 63, '1.5': 63, '2.0': 63} | 3.0 |
| S3_vwap_continuation | 30 | 90 | {'1.0': 30, '1.5': 30, '2.0': 30} | 3.0 |
| S3_vwap_reversal | 24 | 72 | {'1.0': 24, '1.5': 24, '2.0': 24} | 3.0 |
| S3_vwap_or_anchored_continuation | 31 | 93 | {'1.0': 31, '1.5': 31, '2.0': 31} | 3.0 |
| S3_vwap_or_anchored_reversal | 33 | 99 | {'1.0': 33, '1.5': 33, '2.0': 33} | 3.0 |
| S4_volume_profile_continuation | 16 | 48 | {'1.0': 16, '1.5': 16, '2.0': 16} | 3.0 |
| S4_volume_profile_reversal | 33 | 99 | {'1.0': 33, '1.5': 33, '2.0': 33} | 3.0 |
| S5_momentum_continuation | 45 | 135 | {'1.0': 45, '1.5': 45, '2.0': 45} | 3.0 |
| S5_exhaustion_reversal | 26 | 78 | {'1.0': 26, '1.5': 26, '2.0': 26} | 3.0 |

All statistics use per-target-multiple rows; pooled rows exist only to verify the 3x identity.

## 4. The five experiments (primary OR 09:00-09:15; 1.5R target shown; 1R/2R rows in the JSON)

### S1 - ORB baseline (control)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 71 | 71 | 0.31 (0.214, 0.425) | -1.18 (-1.436, -0.901) | 0.135 | 84.3 | 0.592 / -1.976 | 9.66 / 10.34 |
| development | 36 | 36 | 0.306 (0.18, 0.469) | -1.221 (-1.578, -0.863) | 0.116 | 44.45 | 0.522 / -1.988 | 9.32 / 10.71 |
| validation | 18 | 18 | 0.278 (0.125, 0.509) | -1.22 (-1.724, -0.602) | 0.144 | 23.57 | 0.737 / -1.972 | 14.03 / 7.39 |
| out_of_sample | 17 | 17 | 0.353 (0.173, 0.587) | -1.053 (-1.631, -0.44) | 0.168 | 15.89 | 0.6 / -1.954 | 11.36 / 10.82 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.228 | -0.12 |
| optimistic | 2.5 | 2.52 | -0.498 | -0.385 |
| snapshot | 8.8 | 8.82 | -1.18 | -1.053 |
| stressed | 12.0 | 12.02 | -1.527 | -1.392 |
| pessimistic | 15.0 | 15.02 | -1.852 | -1.71 |

Concentration: top-1 event = 0.045 of positive gross R; top-3 = 0.136. Top events: [{'date': '2026-10-05', 'gross_R': 1.5}, {'date': '2026-10-26', 'gross_R': 1.5}, {'date': '2026-11-09', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=70 exp=-1.169; OOS n=17 exp=-1.053 (1.5R, snapshot costs).

### S2-A - ORB + liquidity sweep (continuation confirmation)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 27 | 27 | 0.222 (0.106, 0.408) | -1.394 (-1.767, -0.991) | 0.084 | 38.85 | 0.576 / -1.957 | 12.56 / 10.23 |
| development | 15 | 15 | 0.267 (0.109, 0.52) | -1.298 (-1.816, -0.745) | 0.104 | 20.47 | 0.565 / -1.976 | 12.56 / 10.23 |
| validation | 6 | 6 | 0.167 (0.03, 0.564) | -1.521 (-1.982, -0.708) | 0.052 | 7.12 | 0.498 / -1.925 | 13.3 / 8.13 |
| out_of_sample | 6 | 6 | 0.167 (0.03, 0.564) | -1.508 (-2.002, -0.607) | 0.072 | 7.74 | 0.698 / -1.949 | 13.51 / 12.57 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.447 | -0.585 |
| optimistic | 2.5 | 2.52 | -0.716 | -0.847 |
| snapshot | 8.8 | 8.82 | -1.394 | -1.508 |
| stressed | 12.0 | 12.02 | -1.739 | -1.843 |
| pessimistic | 15.0 | 15.02 | -2.062 | -2.157 |

Concentration: top-1 event = 0.167 of positive gross R; top-3 = 0.5. Top events: [{'date': '2026-09-23', 'gross_R': 1.5}, {'date': '2026-11-11', 'gross_R': 1.5}, {'date': '2026-08-13', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=26 exp=-1.371; OOS n=6 exp=-1.508 (1.5R, snapshot costs).

### S2-B - ORB + liquidity (failed-breakout reversal)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 63 | 63 | 0.365 (0.257, 0.489) | -0.44 (-0.719, -0.154) | 0.472 | 30.74 | 1.077 / -1.312 | 2.78 / 2.69 |
| development | 32 | 32 | 0.406 (0.255, 0.577) | -0.384 (-0.799, 0.047) | 0.531 | 15.02 | 1.069 / -1.378 | 3.91 / 2.57 |
| validation | 16 | 16 | 0.438 (0.231, 0.668) | -0.264 (-0.847, 0.35) | 0.649 | 8.48 | 1.116 / -1.338 | 2.31 / 6.91 |
| out_of_sample | 15 | 15 | 0.2 (0.07, 0.452) | -0.746 (-1.18, -0.251) | 0.215 | 10.51 | 1.019 / -1.187 | 2.6 / 2.39 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.085 | -0.435 |
| optimistic | 2.5 | 2.52 | -0.186 | -0.523 |
| snapshot | 8.8 | 8.82 | -0.44 | -0.746 |
| stressed | 12.0 | 12.02 | -0.569 | -0.859 |
| pessimistic | 15.0 | 15.02 | -0.69 | -0.965 |

Concentration: top-1 event = 0.044 of positive gross R; top-3 = 0.133. Top events: [{'date': '2026-09-22', 'gross_R': 1.5}, {'date': '2026-10-08', 'gross_R': 1.5}, {'date': '2026-08-26', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=62 exp=-0.429; OOS n=15 exp=-0.746 (1.5R, snapshot costs).

### S3-A - ORB + session-VWAP rejection (continuation)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 30 | 30 | 0.4 (0.246, 0.577) | -0.867 (-1.296, -0.447) | 0.218 | 25.77 | 0.604 / -1.847 | 7.14 / 7.01 |
| development | 12 | 12 | 0.167 (0.047, 0.448) | -1.433 (-1.935, -0.8) | 0.08 | 15.19 | 0.745 / -1.868 | 3.49 / 7.01 |
| validation | 11 | 11 | 0.545 (0.28, 0.787) | -0.579 (-1.307, 0.138) | 0.354 | 6.38 | 0.582 / -1.973 | 10.68 / 6.36 |
| out_of_sample | 7 | 7 | 0.571 (0.25, 0.842) | -0.349 (-1.182, 0.336) | 0.481 | 2.95 | 0.565 / -1.567 | 6.75 / 9.83 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.002 | 0.427 |
| optimistic | 2.5 | 2.52 | -0.248 | 0.206 |
| snapshot | 8.8 | 8.82 | -0.867 | -0.349 |
| stressed | 12.0 | 12.02 | -1.181 | -0.631 |
| pessimistic | 15.0 | 15.02 | -1.476 | -0.896 |

Concentration: top-1 event = 0.083 of positive gross R; top-3 = 0.25. Top events: [{'date': '2026-10-16', 'gross_R': 1.5}, {'date': '2026-09-29', 'gross_R': 1.5}, {'date': '2026-11-16', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=29 exp=-0.918; OOS n=7 exp=-0.349 (1.5R, snapshot costs).

### S3-B - ORB + session-VWAP cross (reversal)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 24 | 24 | 0.458 (0.279, 0.649) | -0.24 (-0.677, 0.195) | 0.613 | 6.38 | 0.829 / -1.145 | 1.44 / 1.77 |
| development | 16 | 16 | 0.438 (0.231, 0.668) | -0.251 (-0.696, 0.223) | 0.565 | 5.62 | 0.745 / -1.025 | 0.85 / 1.6 |
| validation | 4 | 4 | 0.5 (0.15, 0.85) | -0.048 (-1.281, 1.185) | 0.925 | 1.5 | 1.185 / -1.281 | 2.32 / 3.39 |
| out_of_sample | 4 | 4 | 0.5 (0.15, 0.85) | -0.391 (-1.546, 0.764) | 0.494 | 1.46 | 0.764 / -1.546 | 4.86 / 1.73 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | 0.033 | -0.082 |
| optimistic | 2.5 | 2.52 | -0.045 | -0.17 |
| snapshot | 8.8 | 8.82 | -0.24 | -0.391 |
| stressed | 12.0 | 12.02 | -0.339 | -0.503 |
| pessimistic | 15.0 | 15.02 | -0.432 | -0.609 |

Concentration: top-1 event = 0.116 of positive gross R; top-3 = 0.349. Top events: [{'date': '2026-11-02', 'gross_R': 1.5}, {'date': '2026-09-24', 'gross_R': 1.5}, {'date': '2026-08-26', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=24 exp=-0.24; OOS n=4 exp=-0.391 (1.5R, snapshot costs).

### S3-A' - ORB + OR-anchored VWAP rejection (continuation)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 31 | 31 | 0.355 (0.211, 0.531) | -1.002 (-1.412, -0.546) | 0.185 | 29.98 | 0.641 / -1.906 | 9.21 / 8.09 |
| development | 15 | 15 | 0.4 (0.198, 0.643) | -0.924 (-1.576, -0.25) | 0.203 | 12.62 | 0.587 / -1.931 | 8.18 / 7.99 |
| validation | 8 | 8 | 0.375 (0.137, 0.694) | -0.882 (-1.785, -0.034) | 0.23 | 8.05 | 0.704 / -1.833 | 11.63 / 7.51 |
| out_of_sample | 8 | 8 | 0.25 (0.071, 0.591) | -1.27 (-1.95, -0.489) | 0.122 | 9.07 | 0.705 / -1.929 | 5.14 / 16.16 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.115 | -0.377 |
| optimistic | 2.5 | 2.52 | -0.367 | -0.631 |
| snapshot | 8.8 | 8.82 | -1.002 | -1.27 |
| stressed | 12.0 | 12.02 | -1.325 | -1.595 |
| pessimistic | 15.0 | 15.02 | -1.628 | -1.9 |

Concentration: top-1 event = 0.091 of positive gross R; top-3 = 0.273. Top events: [{'date': '2026-10-21', 'gross_R': 1.5}, {'date': '2026-11-19', 'gross_R': 1.5}, {'date': '2026-09-17', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=31 exp=-1.002; OOS n=8 exp=-1.27 (1.5R, snapshot costs).

### S3-B' - ORB + OR-anchored VWAP cross (reversal)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 33 | 33 | 0.424 (0.272, 0.592) | -0.106 (-0.492, 0.304) | 0.836 | 11.99 | 1.27 / -1.119 | 1.64 / 1.46 |
| development | 18 | 18 | 0.667 (0.437, 0.837) | 0.473 (-0.098, 1.017) | 2.169 | 3.61 | 1.316 / -1.213 | 2.34 / 1.16 |
| validation | 8 | 8 | 0.125 (0.022, 0.471) | -0.94 (-1.198, -0.468) | 0.083 | 6.45 | 0.679 / -1.171 | 0.96 / 2.5 |
| out_of_sample | 7 | 7 | 0.143 (0.026, 0.513) | -0.639 (-1.125, 0.054) | 0.228 | 5.79 | 1.32 / -0.965 | 1.31 / 1.45 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | 0.065 | -0.518 |
| optimistic | 2.5 | 2.52 | 0.016 | -0.552 |
| snapshot | 8.8 | 8.82 | -0.106 | -0.639 |
| stressed | 12.0 | 12.02 | -0.167 | -0.683 |
| pessimistic | 15.0 | 15.02 | -0.225 | -0.724 |

Concentration: top-1 event = 0.074 of positive gross R; top-3 = 0.222. Top events: [{'date': '2026-09-15', 'gross_R': 1.5}, {'date': '2026-09-08', 'gross_R': 1.5}, {'date': '2026-10-01', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=32 exp=-0.072; OOS n=7 exp=-0.639 (1.5R, snapshot costs).

### S4-A - ORB + value-area breakout (continuation)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 16 | 16 | 0.5 (0.28, 0.72) | -0.674 (-1.351, -0.033) | 0.327 | 9.27 | 0.655 / -2.002 | 23.62 / 2.95 |
| development | 7 | 7 | 0.429 (0.158, 0.75) | -0.893 (-1.645, -0.064) | 0.22 | 6.01 | 0.587 / -2.002 | 17.39 / 2.5 |
| validation | 4 | 4 | 0.5 (0.15, 0.85) | -0.608 (-2.002, 0.787) | 0.393 | 4.0 | 0.787 / -2.002 | 17.99 / 2.37 |
| out_of_sample | 5 | 5 | 0.6 (0.231, 0.882) | -0.419 (-1.502, 0.663) | 0.476 | 2.0 | 0.636 / -2.002 | 34.43 / 5.23 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | 0.248 | 0.498 |
| optimistic | 2.5 | 2.52 | -0.014 | 0.237 |
| snapshot | 8.8 | 8.82 | -0.674 | -0.419 |
| stressed | 12.0 | 12.02 | -1.009 | -0.753 |
| pessimistic | 15.0 | 15.02 | -1.323 | -1.066 |

Concentration: top-1 event = 0.125 of positive gross R; top-3 = 0.375. Top events: [{'date': '2026-10-26', 'gross_R': 1.5}, {'date': '2026-11-09', 'gross_R': 1.5}, {'date': '2026-09-23', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=16 exp=-0.674; OOS n=5 exp=-0.419 (1.5R, snapshot costs).

### S4-B - ORB + value-area rejection (reversal)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 33 | 33 | 0.364 (0.222, 0.534) | -0.064 (-0.402, 0.298) | 0.867 | 5.21 | 1.149 / -0.757 | 0.92 / 0.98 |
| development | 19 | 19 | 0.368 (0.191, 0.59) | -0.077 (-0.501, 0.385) | 0.835 | 3.57 | 1.067 / -0.745 | 1.02 / 1.43 |
| validation | 7 | 7 | 0.143 (0.026, 0.513) | -0.543 (-1.079, 0.145) | 0.274 | 2.69 | 1.436 / -0.873 | 0.42 / 1.23 |
| out_of_sample | 7 | 7 | 0.571 (0.25, 0.842) | 0.451 (-0.29, 1.083) | 2.831 | 1.19 | 1.221 / -0.575 | 0.92 / 0.73 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | 0.071 | 0.547 |
| optimistic | 2.5 | 2.52 | 0.033 | 0.52 |
| snapshot | 8.8 | 8.82 | -0.064 | 0.451 |
| stressed | 12.0 | 12.02 | -0.113 | 0.417 |
| pessimistic | 15.0 | 15.02 | -0.159 | 0.384 |

Concentration: top-1 event = 0.093 of positive gross R; top-3 = 0.28. Top events: [{'date': '2026-10-20', 'gross_R': 1.5}, {'date': '2026-11-19', 'gross_R': 1.5}, {'date': '2026-11-18', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=33 exp=-0.064; OOS n=7 exp=0.451 (1.5R, snapshot costs).

### S5-A - ORB + momentum (non-exhausted breakouts only)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 45 | 45 | 0.267 (0.16, 0.41) | -1.33 (-1.611, -0.997) | 0.091 | 60.36 | 0.498 / -1.995 | 12.56 / 10.23 |
| development | 22 | 22 | 0.273 (0.132, 0.482) | -1.32 (-1.775, -0.866) | 0.093 | 29.55 | 0.498 / -2.002 | 12.33 / 12.39 |
| validation | 12 | 12 | 0.167 (0.047, 0.448) | -1.576 (-2.002, -0.961) | 0.05 | 19.4 | 0.498 / -1.99 | 18.91 / 8.36 |
| out_of_sample | 11 | 11 | 0.364 (0.152, 0.646) | -1.082 (-1.764, -0.4) | 0.143 | 9.9 | 0.498 / -1.985 | 11.36 / 10.79 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.336 | -0.093 |
| optimistic | 2.5 | 2.52 | -0.618 | -0.374 |
| snapshot | 8.8 | 8.82 | -1.33 | -1.082 |
| stressed | 12.0 | 12.02 | -1.692 | -1.442 |
| pessimistic | 15.0 | 15.02 | -2.031 | -1.779 |

Concentration: top-1 event = 0.083 of positive gross R; top-3 = 0.25. Top events: [{'date': '2026-08-18', 'gross_R': 1.5}, {'date': '2026-08-28', 'gross_R': 1.5}, {'date': '2026-09-11', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=44 exp=-1.315; OOS n=11 exp=-1.082 (1.5R, snapshot costs).

### S5-B - ORB + exhaustion (reversal on exhausted breakouts)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 26 | 26 | 0.423 (0.255, 0.611) | -0.945 (-1.425, -0.464) | 0.182 | 23.55 | 0.498 / -2.002 | 12.44 / 7.77 |
| development | 14 | 14 | 0.357 (0.163, 0.612) | -1.109 (-1.645, -0.395) | 0.138 | 15.02 | 0.498 / -2.002 | 11.65 / 5.97 |
| validation | 6 | 6 | 0.5 (0.188, 0.812) | -0.752 (-1.586, 0.081) | 0.249 | 3.51 | 0.498 / -2.002 | 9.35 / 9.97 |
| out_of_sample | 6 | 6 | 0.5 (0.188, 0.812) | -0.752 (-1.586, 0.081) | 0.249 | 6.01 | 0.498 / -2.002 | 23.05 / 11.45 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | 0.055 | 0.248 |
| optimistic | 2.5 | 2.52 | -0.229 | -0.036 |
| snapshot | 8.8 | 8.82 | -0.945 | -0.752 |
| stressed | 12.0 | 12.02 | -1.308 | -1.116 |
| pessimistic | 15.0 | 15.02 | -1.649 | -1.457 |

Concentration: top-1 event = 0.091 of positive gross R; top-3 = 0.273. Top events: [{'date': '2026-08-14', 'gross_R': 1.5}, {'date': '2026-08-21', 'gross_R': 1.5}, {'date': '2026-08-25', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=26 exp=-0.945; OOS n=6 exp=-0.752 (1.5R, snapshot costs).

Continuation and reversal variants are reported separately throughout; they are never pooled.

## 5. Secondary opening-range experiments (baseline strategy only)

| variant | label | independent events (all) | OOS events | OOS exp R (1.5R) | OOS PF | verdict |
|---|---|---:|---:|---:|---:|---|
| or5_0900 | [SECONDARY: 5-min OR 09:00-09:05] baseline | 72 | 18 | -1.177 | 0.132 | reported |
| or30_0900 | [SECONDARY: 30-min OR 09:00-09:30] baseline | 70 | 17 | -0.741 | 0.269 | reported |
| or15_0800 | [SECONDARY: Frankfurt-open 08:00-08:15 Berlin] baseline | 72 | 18 | -0.95 | 0.199 | reported |

Secondary sensitivity research only; never merged with the primary experiment.

## 6. Event overlap across experiments (information multiplicity)

- S1_baseline & S2_liquidity_continuation: 27 shared event dates
- S1_baseline & S2_liquidity_reversal: 63 shared event dates
- S1_baseline & S3_vwap_continuation: 30 shared event dates
- S1_baseline & S3_vwap_or_anchored_continuation: 31 shared event dates
- S1_baseline & S3_vwap_or_anchored_reversal: 33 shared event dates
- S1_baseline & S3_vwap_reversal: 24 shared event dates
- S1_baseline & S4_volume_profile_continuation: 16 shared event dates
- S1_baseline & S4_volume_profile_reversal: 33 shared event dates
- S1_baseline & S5_exhaustion_reversal: 26 shared event dates
- S1_baseline & S5_momentum_continuation: 45 shared event dates

## 7. Final comparison (1.5R target, snapshot costs, OOS cohort)

| Experiment | Independent events | OOS expectancy | OOS PF | Max DD | Cost sensitivity | Evidence quality |
|---|---:|---:|---:|---:|---|---|
| S1_baseline | 71 | -1.053 | 0.168 | 15.89 | -1.007 | consistent NEGATIVE across cohorts (small n) |
| S2_liquidity_continuation | 27 | -1.508 | 0.072 | 7.74 | -0.996 | insufficient (n<10 OOS events) |
| S2_liquidity_reversal | 63 | -0.746 | 0.215 | 10.51 | -0.336 | consistent NEGATIVE across cohorts (small n) |
| S3_vwap_continuation | 30 | -0.349 | 0.481 | 2.95 | -0.837 | insufficient (n<10 OOS events) |
| S3_vwap_reversal | 24 | -0.391 | 0.494 | 1.46 | -0.333 | insufficient (n<10 OOS events) |
| S3_vwap_or_anchored_continuation | 31 | -1.27 | 0.122 | 9.07 | -0.964 | insufficient (n<10 OOS events) |
| S3_vwap_or_anchored_reversal | 33 | -0.639 | 0.228 | 5.79 | -0.131 | insufficient (n<10 OOS events) |
| S4_volume_profile_continuation | 16 | -0.419 | 0.476 | 2.0 | -0.99 | insufficient (n<10 OOS events) |
| S4_volume_profile_reversal | 33 | 0.451 | 2.831 | 1.19 | -0.103 | insufficient (n<10 OOS events) |
| S5_momentum_continuation | 45 | -1.082 | 0.143 | 9.9 | -1.068 | consistent NEGATIVE across cohorts (small n) |
| S5_exhaustion_reversal | 26 | -0.752 | 0.249 | 6.01 | -1.08 | insufficient (n<10 OOS events) |

Cost sensitivity = OOS expectancy(stressed 12.0-pt spread) - OOS expectancy(optimistic 2.5-pt spread), in R. Commission is unverified and would shift every row further down.

## 8. Answers

1. **Does ORB alone show evidence of an edge?** OOS expectancy -1.053 R (n=17, 95% CI [-1.631, -0.44], PF 0.168; scenario expectancy R: zero -0.12, optimistic -0.385, snapshot -1.053, pessimistic -1.71). The 95% OOS CI is entirely negative and excludes zero: net of costs, ORB alone shows no positive edge, and none of the zero-to-pessimistic cost scenarios rescues it.
2. **Which additional feature improves results relative to ORB alone?** OOS deltas vs baseline (1.5R): S2_liquidity_continuation -0.455, S2_liquidity_reversal 0.307, S3_vwap_continuation 0.704, S3_vwap_reversal 0.662, S3_vwap_or_anchored_continuation -0.217, S3_vwap_or_anchored_reversal 0.414, S4_volume_profile_continuation 0.634, S4_volume_profile_reversal 1.504, S5_momentum_continuation -0.029, S5_exhaustion_reversal 0.301. Given the CIs, apparent improvements are within noise; no claim is made.
3. **Which feature improves consistently across chronological cohorts?** Sign-consistent across dev/val/OOS at the headline target - positive: none; negative: S1_baseline, S2_liquidity_reversal, S5_momentum_continuation. No feature improves results in a positive direction consistently; where consistency exists it is negative.
4. **Which feature adds information beyond what the others already describe?** The continuation variants share most of their event dates with the baseline (they are the same breakouts, filtered), so they re-describe the same information. The reversal variants condition on a different event (failed breakouts) and are informationally distinct, but their samples are too small to demonstrate incremental value.
5. **Most robust to costs:** overall: S4_volume_profile_reversal (stressed-minus-optimistic delta = -0.103 R, only 7 OOS events); among variants with >= 10 OOS events: S2_liquidity_reversal (stressed-minus-optimistic delta = -0.336 R, only 15 OOS events). Every variant degrades materially as spread widens and commission is unverified, so 'most robust' here is relative only, not an endorsement.
6. **Are results concentrated in a few unusually profitable events?** S1_baseline: top1 0.045, top3 0.136; S2_liquidity_continuation: top1 0.167, top3 0.5; S2_liquidity_reversal: top1 0.044, top3 0.133; S3_vwap_continuation: top1 0.083, top3 0.25; S3_vwap_reversal: top1 0.116, top3 0.349; S3_vwap_or_anchored_continuation: top1 0.091, top3 0.273; S3_vwap_or_anchored_reversal: top1 0.074, top3 0.222; S4_volume_profile_continuation: top1 0.125, top3 0.375; S4_volume_profile_reversal: top1 0.093, top3 0.28; S5_momentum_continuation: top1 0.083, top3 0.25; S5_exhaustion_reversal: top1 0.091, top3 0.273. With samples this small a single day can dominate a variant's expectancy.
7. **Is the evidence sufficient to justify prospective shadow testing?** No experiment shows a cost-robust, cohort-consistent positive expectancy with an adequate sample. If the team still wants one paper-only shadow probe, S2-B (failed-breakout reversal) has the clearest mechanistic rationale independent of its noisy simulation numbers - that is a hypothesis preference, not a statistical conclusion.

## 9. Overfitting & multiple-comparison caveats

- All thresholds fixed before evaluation; nothing tuned on validation or OOS.
- 11 primary variant rows + 3 secondary OR variants = 14 headline comparisons on the same ~70 days; some positive rows would appear by chance even with zero true edge.
- Breakout-triggered variants are correlated subsets of one underlying event set; figures must not be added or compared as if independent.
- n of roughly 10-20 OOS events per variant supports no significance claim; CIs shown for transparency.

## 10. Determinism

- The full pipeline ran twice in-process; the serialized results JSON is identical across runs (sha256 0e0b39cc627d3bc7...).

## 11. Isolation & non-promotion

- No changes to the Asian-breakout study or any existing baseline.
- No strategy promoted to execution eligibility; no orders sent; runner not activated.