# Execution-Model Audit — GER40 ORB backtester on Dukascopy bid M1 data

Scope: the frozen ORB simulation (`backend/tests/ger40_orb_research.py` `simulate_trade`, `attach_trades`, `costs_pts`/`net_R`, `eval_variant`) as used by the Dukascopy-dataset run `Germany_40_20261122_174838_ef29a0`. Evidence: `audit/execution_checks.json`. No rules or parameters changed.

## 1. What the data can and cannot support

| question | answer |
|---|---|
| Bid/ask execution | **Not directly modelled — impossible with this data.** The CSV is bid-only; historical ask/spread is unrecoverable. |
| Spread | Applied as an explicit per-fill cost scenario (half-spread added per fill), never inside prices. Five scenarios: 0 / 2.5 / 8.8 / 12.0 / 15.0 index points. |
| Deriv live snapshot vs Dukascopy history | The 8.8-pt "snapshot" scenario is a **Deriv MT5 live spread** measured on the broker symbol — it is NOT historical Dukascopy spread and is NOT present in the bid CSV. It must be read only as a broker-specific cost overlay. (Labelled accordingly in the code and reports now.) |
| Entry slippage | Modelled: 1 tick (0.01) per fill + half-spread, entry AND exit. Entry itself fills at the next M1 open (bid data), market-fill convention. |
| Exit slippage | Same per-fill model; exits at the exact stop/target level or the EOD close. |
| Stop-loss execution | Modelled as a level fill. **Gap-through stops are NOT repriced** — if an M1 bar opens beyond the stop, the simulator still books the stop price. Quantified below. |
| Take-profit execution | Level fill (limit-order convention). Gap-through targets keep the level fill — favourable. Same-candle stop+target ambiguity resolves **stop-first** (conservative). |
| Commission | **UNVERIFIED on both Deriv and Dukascopy** — excluded from every figure, never silently zeroed. True net costs are at least as large as reported. |

## 2. Quantified checks on the actual run (1.5R target, all cohorts)

| check | result |
|---|---|
| Trades whose exit bar **opened beyond the stop** (unmodelled adverse slippage) | **0** occurrences (gap-through-stop error = 0.00 R cumulative) |
| Trades whose exit bar **opened beyond the target** (favourable gap) | **0** occurrences |
| Same-candle stop+target ambiguity | resolved stop-first by construction (conservative; count is relevant only for 1-tick-R situations) |
| 1-candle resolution limit | intra-candle path invisible; the stop-first convention understates results — correct for research |
| M5 ATR look-ahead | **Confirmed defect** (inherited, not introduced by the CSV import): ATR for minute *t* is stamped from the M5 bar opening at-or-before *t* (`searchsorted side='right'−1`), so during 1–4 minutes per M5 bar the ATR embeds candles that had not yet closed. ~79.8% of trading-window minutes sit on a still-forming M5 bar; mean ATR error vs strictly-closed-bar ATR 3.4% sustained (p99 17%). Affects descriptive features (`or_width_atr`, `dist_beyond_or_atr`), the retest-tolerance zone, and the S5 exhaustion classification. Bounded at ≤ 4 minutes of information leak; does not touch entry/stop/target price logic. |
| session / DST handling | verified: first-bar UTC-hour distribution {7: 296, 8: 213} = CEST/CET split, DST-correct 09:00–09:15 Berlin anchoring |

## 3. Gross market behaviour vs broker-specific net performance

Because the historical spread of the traded feed is unrecoverable from bid-only data:

- **Gross rows (zero-cost scenario) are the only pure market-behaviour results.**
- Every net row at any spread scenario (2.5 / 8.8 / 12.0 / 15.0) is a *broker-specific what-if* laid over Dukascopy bid fills — the 8.8-pt snapshot is a Deriv number, nothing more.
- Direction of optimism: Dukascopy GER40 quoted spreads at the strategy's entry times are typically of the same order or lower than 8.8 pts, but this is unverifiable from the file; commission is similarly unverified. Therefore **no net figure — favourable or unfavourable — may be treated as realistic broker net performance**, and nothing in this research qualifies for execution eligibility (existing gate, unchanged).

## 4. Environment hazard found and fixed

Under pandas ≥ 3 the CSV-loader shims produced `datetime64[µs]` timestamps, which shrinks every nanosecond-division in the engine by 1000× (operating-window gap gates wrongly pass 6–26-minute holes, `hold_min`, retest minutes and sweep windows mis-measure). The stored run used pandas 2.2.3 (ns) and is unaffected — bit-exact reproduction achieved in this audit. Both loaders now pin `datetime64[ns, UTC]` explicitly, so the engine behaves identically on any pandas version.
