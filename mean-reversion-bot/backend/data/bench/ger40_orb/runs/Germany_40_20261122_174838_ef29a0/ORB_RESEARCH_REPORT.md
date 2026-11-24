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

- Source: imported CSV dataset 'Germany 40' (deuidxeur-m1-bid-2024-11-22-2026-11-22.csv), symbol 'Germany 40', 674,842 unique M1 bars.
- 674,842 unique M1 bars (0 duplicate timestamps removed), 509/515 days pass the primary OR gates.
- Candles per day distribution: {'1114': 1, '1120': 1, '1122': 1, '1128': 1, '1191': 1, '1201': 1, '1204': 1, '1217': 1, '1224': 1, '1226': 1, '1229': 1, '1231': 1, '1236': 1, '1237': 1, '1239': 1, '1241': 1, '1250': 2, '1252': 1, '1253': 1, '1254': 1, '1257': 1, '1259': 1, '1262': 2, '1263': 1, '1264': 2, '1265': 3, '1268': 2, '1269': 3, '1271': 1, '1275': 2, '1276': 3, '1277': 1, '1278': 3, '1280': 2, '1282': 1, '1284': 2, '1285': 3, '1286': 2, '1287': 5, '1288': 1, '1289': 3, '1290': 5, '1291': 8, '1292': 3, '1293': 1, '1294': 5, '1295': 5, '1296': 2, '1297': 10, '1298': 7, '1299': 4, '1300': 4, '1301': 4, '1302': 6, '1303': 7, '1304': 9, '1305': 8, '1306': 4, '1307': 5, '1308': 7, '1309': 6, '1310': 2, '1311': 4, '1312': 7, '1313': 17, '1314': 8, '1315': 10, '1316': 13, '1317': 19, '1318': 14, '1319': 26, '1320': 17, '1321': 7, '1322': 7, '1323': 12, '1324': 14, '1325': 7, '1326': 7, '1327': 11, '1328': 10, '1329': 14, '1330': 12, '1331': 13, '1332': 20, '1333': 17, '1334': 36, '1335': 16} (a full day is ~1380 candles = 23 h).
- Days with any intraday gap > 1 min: 483. 2024-11-22: max gap 2.0 min, resumes 2024-11-22 01:15:00+01:00 Berlin; 2024-11-25: max gap 4.0 min, resumes 2024-11-25 00:14:00+01:00 Berlin; 2024-11-26: max gap 2.0 min, resumes 2024-11-26 01:15:00+01:00 Berlin; 2024-11-27: max gap 2.0 min, resumes 2024-11-27 00:45:00+01:00 Berlin; 2024-11-28: max gap 6.0 min, resumes 2024-11-28 00:43:00+01:00 Berlin; 2024-11-29: max gap 3.0 min, resumes 2024-11-29 00:28:00+01:00 Berlin; 2024-12-02: max gap 4.0 min, resumes 2024-12-02 01:15:00+01:00 Berlin; 2024-12-03: max gap 3.0 min, resumes 2024-12-03 00:15:00+01:00 Berlin; 2024-12-04: max gap 7.0 min, resumes 2024-12-04 00:30:00+01:00 Berlin; 2024-12-05: max gap 5.0 min, resumes 2024-12-05 00:35:00+01:00 Berlin; 2024-12-06: max gap 5.0 min, resumes 2024-12-06 00:59:00+01:00 Berlin; 2024-12-09: max gap 3.0 min, resumes 2024-12-09 00:36:00+01:00 Berlin; 2024-12-10: max gap 3.0 min, resumes 2024-12-10 00:18:00+01:00 Berlin; 2024-12-11: max gap 5.0 min, resumes 2024-12-11 00:06:00+01:00 Berlin; 2024-12-12: max gap 5.0 min, resumes 2024-12-12 00:20:00+01:00 Berlin; 2024-12-13: max gap 2.0 min, resumes 2024-12-13 01:15:00+01:00 Berlin; 2024-12-16: max gap 4.0 min, resumes 2024-12-16 01:15:00+01:00 Berlin; 2024-12-17: max gap 4.0 min, resumes 2024-12-17 00:50:00+01:00 Berlin; 2024-12-18: max gap 5.0 min, resumes 2024-12-18 00:50:00+01:00 Berlin; 2024-12-19: max gap 3.0 min, resumes 2024-12-19 01:15:00+01:00 Berlin; 2024-12-20: max gap 3.0 min, resumes 2024-12-20 01:34:00+01:00 Berlin; 2024-12-23: max gap 3.0 min, resumes 2024-12-23 01:15:00+01:00 Berlin; 2024-12-24: max gap 10.0 min, resumes 2024-12-24 00:25:00+01:00 Berlin; 2024-12-26: max gap 5.0 min, resumes 2024-12-26 00:34:00+01:00 Berlin; 2024-12-27: max gap 3.0 min, resumes 2024-12-27 01:15:00+01:00 Berlin; 2024-12-30: max gap 4.0 min, resumes 2024-12-30 01:15:00+01:00 Berlin; 2024-12-31: max gap 2.0 min, resumes 2024-12-31 03:39:00+01:00 Berlin; 2025-01-02: max gap 7.0 min, resumes 2025-01-02 01:15:00+01:00 Berlin; 2025-01-03: max gap 3.0 min, resumes 2025-01-03 01:15:00+01:00 Berlin; 2025-01-06: max gap 4.0 min, resumes 2025-01-06 01:15:00+01:00 Berlin; 2025-01-07: max gap 2.0 min, resumes 2025-01-07 02:37:00+01:00 Berlin; 2025-01-08: max gap 5.0 min, resumes 2025-01-08 01:15:00+01:00 Berlin; 2025-01-09: max gap 4.0 min, resumes 2025-01-09 01:15:00+01:00 Berlin; 2025-01-10: max gap 4.0 min, resumes 2025-01-10 01:15:00+01:00 Berlin; 2025-01-13: max gap 2.0 min, resumes 2025-01-13 01:15:00+01:00 Berlin; 2025-01-14: max gap 3.0 min, resumes 2025-01-14 01:15:00+01:00 Berlin; 2025-01-15: max gap 11.0 min, resumes 2025-01-15 00:58:00+01:00 Berlin; 2025-01-16: max gap 7.0 min, resumes 2025-01-16 00:39:00+01:00 Berlin; 2025-01-17: max gap 2.0 min, resumes 2025-01-17 01:15:00+01:00 Berlin; 2025-01-20: max gap 144.0 min, resumes 2025-01-20 01:15:00+01:00 Berlin; 2025-01-21: max gap 4.0 min, resumes 2025-01-21 01:15:00+01:00 Berlin; 2025-01-22: max gap 3.0 min, resumes 2025-01-22 01:15:00+01:00 Berlin; 2025-01-23: max gap 9.0 min, resumes 2025-01-23 00:25:00+01:00 Berlin; 2025-01-24: max gap 5.0 min, resumes 2025-01-24 00:17:00+01:00 Berlin; 2025-01-27: max gap 2.0 min, resumes 2025-01-27 01:15:00+01:00 Berlin; 2025-01-28: max gap 2.0 min, resumes 2025-01-28 01:59:00+01:00 Berlin; 2025-01-29: max gap 9.0 min, resumes 2025-01-29 01:15:00+01:00 Berlin; 2025-01-30: max gap 6.0 min, resumes 2025-01-30 01:15:00+01:00 Berlin; 2025-01-31: max gap 21.0 min, resumes 2025-01-31 01:15:00+01:00 Berlin; 2025-02-03: max gap 2.0 min, resumes 2025-02-03 02:39:00+01:00 Berlin; 2025-02-04: max gap 3.0 min, resumes 2025-02-04 01:15:00+01:00 Berlin; 2025-02-05: max gap 3.0 min, resumes 2025-02-05 01:15:00+01:00 Berlin; 2025-02-06: max gap 5.0 min, resumes 2025-02-06 01:15:00+01:00 Berlin; 2025-02-07: max gap 4.0 min, resumes 2025-02-07 01:15:00+01:00 Berlin; 2025-02-10: max gap 3.0 min, resumes 2025-02-10 01:15:00+01:00 Berlin; 2025-02-11: max gap 6.0 min, resumes 2025-02-11 01:15:00+01:00 Berlin; 2025-02-12: max gap 16.0 min, resumes 2025-02-12 01:15:00+01:00 Berlin; 2025-02-13: max gap 4.0 min, resumes 2025-02-13 00:25:00+01:00 Berlin; 2025-02-14: max gap 4.0 min, resumes 2025-02-14 01:15:00+01:00 Berlin; 2025-02-17: max gap 6.0 min, resumes 2025-02-17 00:49:00+01:00 Berlin; 2025-02-18: max gap 4.0 min, resumes 2025-02-18 00:04:00+01:00 Berlin; 2025-02-19: max gap 3.0 min, resumes 2025-02-19 00:54:00+01:00 Berlin; 2025-02-20: max gap 4.0 min, resumes 2025-02-20 00:55:00+01:00 Berlin; 2025-02-21: max gap 3.0 min, resumes 2025-02-21 01:15:00+01:00 Berlin; 2025-02-24: max gap 4.0 min, resumes 2025-02-24 03:23:00+01:00 Berlin; 2025-02-25: max gap 2.0 min, resumes 2025-02-25 01:15:00+01:00 Berlin; 2025-02-26: max gap 7.0 min, resumes 2025-02-26 01:15:00+01:00 Berlin; 2025-02-27: max gap 7.0 min, resumes 2025-02-27 02:04:00+01:00 Berlin; 2025-02-28: max gap 3.0 min, resumes 2025-02-28 01:15:00+01:00 Berlin; 2025-03-03: max gap 26.0 min, resumes 2025-03-03 01:15:00+01:00 Berlin; 2025-03-04: max gap 3.0 min, resumes 2025-03-04 01:15:00+01:00 Berlin; 2025-03-05: max gap 2.0 min, resumes 2025-03-05 01:15:00+01:00 Berlin; 2025-03-06: max gap 4.0 min, resumes 2025-03-06 01:36:00+01:00 Berlin; 2025-03-07: max gap 3.0 min, resumes 2025-03-07 01:15:00+01:00 Berlin; 2025-03-10: max gap 4.0 min, resumes 2025-03-10 01:15:00+01:00 Berlin; 2025-03-11: max gap 3.0 min, resumes 2025-03-11 01:15:00+01:00 Berlin; 2025-03-12: max gap 13.0 min, resumes 2025-03-12 01:15:00+01:00 Berlin; 2025-03-13: max gap 6.0 min, resumes 2025-03-13 01:15:00+01:00 Berlin; 2025-03-14: max gap 3.0 min, resumes 2025-03-14 01:53:00+01:00 Berlin; 2025-03-17: max gap 22.0 min, resumes 2025-03-17 01:15:00+01:00 Berlin; 2025-03-18: max gap 7.0 min, resumes 2025-03-18 01:29:00+01:00 Berlin; 2025-03-19: max gap 7.0 min, resumes 2025-03-19 01:15:00+01:00 Berlin; 2025-03-20: max gap 7.0 min, resumes 2025-03-20 01:30:00+01:00 Berlin; 2025-03-21: max gap 3.0 min, resumes 2025-03-21 01:15:00+01:00 Berlin; 2025-03-24: max gap 4.0 min, resumes 2025-03-24 01:15:00+01:00 Berlin; 2025-03-25: max gap 3.0 min, resumes 2025-03-25 00:10:00+01:00 Berlin; 2025-03-26: max gap 6.0 min, resumes 2025-03-26 00:33:00+01:00 Berlin; 2025-03-27: max gap 3.0 min, resumes 2025-03-27 01:15:00+01:00 Berlin; 2025-03-28: max gap 3.0 min, resumes 2025-03-28 01:15:00+01:00 Berlin; 2025-03-31: max gap 2.0 min, resumes 2025-03-31 02:15:00+02:00 Berlin; 2025-04-01: max gap 2.0 min, resumes 2025-04-01 02:15:00+02:00 Berlin; 2025-04-02: max gap 2.0 min, resumes 2025-04-02 02:15:00+02:00 Berlin; 2025-04-03: max gap 6.0 min, resumes 2025-04-03 02:19:00+02:00 Berlin; 2025-04-04: max gap 2.0 min, resumes 2025-04-04 02:15:00+02:00 Berlin; 2025-04-07: max gap 11.0 min, resumes 2025-04-07 02:24:00+02:00 Berlin; 2025-04-08: max gap 4.0 min, resumes 2025-04-08 02:15:00+02:00 Berlin; 2025-04-09: max gap 3.0 min, resumes 2025-04-09 02:16:00+02:00 Berlin; 2025-04-10: max gap 2.0 min, resumes 2025-04-10 02:15:00+02:00 Berlin; 2025-04-11: max gap 5.0 min, resumes 2025-04-11 02:15:00+02:00 Berlin; 2025-04-14: max gap 9.0 min, resumes 2025-04-14 02:15:00+02:00 Berlin; 2025-04-15: max gap 6.0 min, resumes 2025-04-15 02:15:00+02:00 Berlin; 2025-04-16: max gap 4.0 min, resumes 2025-04-16 02:15:00+02:00 Berlin; 2025-04-17: max gap 3.0 min, resumes 2025-04-17 02:15:00+02:00 Berlin; 2025-04-22: max gap 5.0 min, resumes 2025-04-22 02:40:00+02:00 Berlin; 2025-04-23: max gap 3.0 min, resumes 2025-04-23 04:48:00+02:00 Berlin; 2025-04-24: max gap 3.0 min, resumes 2025-04-24 02:15:00+02:00 Berlin; 2025-04-25: max gap 5.0 min, resumes 2025-04-25 02:51:00+02:00 Berlin; 2025-04-28: max gap 5.0 min, resumes 2025-04-28 00:29:00+02:00 Berlin; 2025-04-29: max gap 2.0 min, resumes 2025-04-29 02:15:00+02:00 Berlin; 2025-04-30: max gap 2.0 min, resumes 2025-04-30 02:15:00+02:00 Berlin; 2025-05-02: max gap 2.0 min, resumes 2025-05-02 04:45:00+02:00 Berlin; 2025-05-05: max gap 3.0 min, resumes 2025-05-05 02:15:00+02:00 Berlin; 2025-05-06: max gap 2.0 min, resumes 2025-05-06 02:15:00+02:00 Berlin; 2025-05-07: max gap 3.0 min, resumes 2025-05-07 02:15:00+02:00 Berlin; 2025-05-08: max gap 2.0 min, resumes 2025-05-08 02:15:00+02:00 Berlin; 2025-05-09: max gap 2.0 min, resumes 2025-05-09 02:15:00+02:00 Berlin; 2025-05-12: max gap 2.0 min, resumes 2025-05-12 02:15:00+02:00 Berlin; 2025-05-14: max gap 2.0 min, resumes 2025-05-14 00:58:00+02:00 Berlin; 2025-05-15: max gap 2.0 min, resumes 2025-05-15 01:00:00+02:00 Berlin; 2025-05-16: max gap 2.0 min, resumes 2025-05-16 01:33:00+02:00 Berlin; 2025-05-19: max gap 7.0 min, resumes 2025-05-19 02:15:00+02:00 Berlin; 2025-05-20: max gap 4.0 min, resumes 2025-05-20 00:40:00+02:00 Berlin; 2025-05-21: max gap 2.0 min, resumes 2025-05-21 02:15:00+02:00 Berlin; 2025-05-22: max gap 2.0 min, resumes 2025-05-22 04:52:00+02:00 Berlin; 2025-05-23: max gap 2.0 min, resumes 2025-05-23 02:15:00+02:00 Berlin; 2025-05-26: max gap 7.0 min, resumes 2025-05-26 02:15:00+02:00 Berlin; 2025-05-27: max gap 4.0 min, resumes 2025-05-27 02:15:00+02:00 Berlin; 2025-05-28: max gap 3.0 min, resumes 2025-05-28 02:15:00+02:00 Berlin; 2025-05-29: max gap 2.0 min, resumes 2025-05-29 03:21:00+02:00 Berlin; 2025-05-30: max gap 3.0 min, resumes 2025-05-30 02:15:00+02:00 Berlin; 2025-06-02: max gap 2.0 min, resumes 2025-06-02 02:15:00+02:00 Berlin; 2025-06-03: max gap 5.0 min, resumes 2025-06-03 02:15:00+02:00 Berlin; 2025-06-04: max gap 4.0 min, resumes 2025-06-04 00:20:00+02:00 Berlin; 2025-06-05: max gap 5.0 min, resumes 2025-06-05 01:40:00+02:00 Berlin; 2025-06-06: max gap 9.0 min, resumes 2025-06-06 02:15:00+02:00 Berlin; 2025-06-09: max gap 4.0 min, resumes 2025-06-09 02:15:00+02:00 Berlin; 2025-06-10: max gap 4.0 min, resumes 2025-06-10 01:12:00+02:00 Berlin; 2025-06-11: max gap 3.0 min, resumes 2025-06-11 00:42:00+02:00 Berlin; 2025-06-12: max gap 5.0 min, resumes 2025-06-12 01:55:00+02:00 Berlin; 2025-06-13: max gap 2.0 min, resumes 2025-06-13 05:50:00+02:00 Berlin; 2025-06-16: max gap 8.0 min, resumes 2025-06-16 02:47:00+02:00 Berlin; 2025-06-17: max gap 2.0 min, resumes 2025-06-17 00:17:00+02:00 Berlin; 2025-06-18: max gap 4.0 min, resumes 2025-06-18 02:15:00+02:00 Berlin; 2025-06-19: max gap 5.0 min, resumes 2025-06-19 02:31:00+02:00 Berlin; 2025-06-20: max gap 4.0 min, resumes 2025-06-20 02:15:00+02:00 Berlin; 2025-06-23: max gap 5.0 min, resumes 2025-06-23 02:15:00+02:00 Berlin; 2025-06-24: max gap 4.0 min, resumes 2025-06-24 02:15:00+02:00 Berlin; 2025-06-25: max gap 5.0 min, resumes 2025-06-25 00:58:00+02:00 Berlin; 2025-06-26: max gap 2.0 min, resumes 2025-06-26 00:59:00+02:00 Berlin; 2025-06-27: max gap 6.0 min, resumes 2025-06-27 02:39:00+02:00 Berlin; 2025-06-30: max gap 3.0 min, resumes 2025-06-30 02:15:00+02:00 Berlin; 2025-07-01: max gap 11.0 min, resumes 2025-07-01 01:08:00+02:00 Berlin; 2025-07-02: max gap 2.0 min, resumes 2025-07-02 00:53:00+02:00 Berlin; 2025-07-03: max gap 4.0 min, resumes 2025-07-03 00:32:00+02:00 Berlin; 2025-07-04: max gap 5.0 min, resumes 2025-07-04 01:26:00+02:00 Berlin; 2025-07-07: max gap 2.0 min, resumes 2025-07-07 02:15:00+02:00 Berlin; 2025-07-08: max gap 2.0 min, resumes 2025-07-08 04:45:00+02:00 Berlin; 2025-07-09: max gap 3.0 min, resumes 2025-07-09 00:23:00+02:00 Berlin; 2025-07-10: max gap 3.0 min, resumes 2025-07-10 00:43:00+02:00 Berlin; 2025-07-11: max gap 2.0 min, resumes 2025-07-11 00:52:00+02:00 Berlin; 2025-07-14: max gap 3.0 min, resumes 2025-07-14 02:15:00+02:00 Berlin; 2025-07-15: max gap 7.0 min, resumes 2025-07-15 01:28:00+02:00 Berlin; 2025-07-16: max gap 2.0 min, resumes 2025-07-16 02:15:00+02:00 Berlin; 2025-07-17: max gap 4.0 min, resumes 2025-07-17 01:16:00+02:00 Berlin; 2025-07-18: max gap 3.0 min, resumes 2025-07-18 00:46:00+02:00 Berlin; 2025-07-21: max gap 5.0 min, resumes 2025-07-21 00:56:00+02:00 Berlin; 2025-07-22: max gap 3.0 min, resumes 2025-07-22 00:18:00+02:00 Berlin; 2025-07-23: max gap 2.0 min, resumes 2025-07-23 01:13:00+02:00 Berlin; 2025-07-24: max gap 3.0 min, resumes 2025-07-24 00:59:00+02:00 Berlin; 2025-07-25: max gap 3.0 min, resumes 2025-07-25 00:25:00+02:00 Berlin; 2025-07-28: max gap 6.0 min, resumes 2025-07-28 00:55:00+02:00 Berlin; 2025-07-29: max gap 5.0 min, resumes 2025-07-29 00:27:00+02:00 Berlin; 2025-07-30: max gap 4.0 min, resumes 2025-07-30 00:23:00+02:00 Berlin; 2025-07-31: max gap 2.0 min, resumes 2025-07-31 02:15:00+02:00 Berlin; 2025-08-01: max gap 3.0 min, resumes 2025-08-01 00:42:00+02:00 Berlin; 2025-08-04: max gap 5.0 min, resumes 2025-08-04 04:59:00+02:00 Berlin; 2025-08-05: max gap 3.0 min, resumes 2025-08-05 02:15:00+02:00 Berlin; 2025-08-06: max gap 6.0 min, resumes 2025-08-06 02:15:00+02:00 Berlin; 2025-08-07: max gap 2.0 min, resumes 2025-08-07 02:15:00+02:00 Berlin; 2025-08-08: max gap 2.0 min, resumes 2025-08-08 02:15:00+02:00 Berlin; 2025-08-11: max gap 4.0 min, resumes 2025-08-11 00:33:00+02:00 Berlin; 2025-08-12: max gap 3.0 min, resumes 2025-08-12 01:05:00+02:00 Berlin; 2025-08-13: max gap 5.0 min, resumes 2025-08-13 00:37:00+02:00 Berlin; 2025-08-14: max gap 5.0 min, resumes 2025-08-14 01:29:00+02:00 Berlin; 2025-08-15: max gap 4.0 min, resumes 2025-08-15 02:15:00+02:00 Berlin; 2025-08-18: max gap 5.0 min, resumes 2025-08-18 01:00:00+02:00 Berlin; 2025-08-19: max gap 8.0 min, resumes 2025-08-19 00:47:00+02:00 Berlin; 2025-08-20: max gap 3.0 min, resumes 2025-08-20 02:15:00+02:00 Berlin; 2025-08-21: max gap 3.0 min, resumes 2025-08-21 02:15:00+02:00 Berlin; 2025-08-22: max gap 6.0 min, resumes 2025-08-22 02:15:00+02:00 Berlin; 2025-08-25: max gap 4.0 min, resumes 2025-08-25 00:39:00+02:00 Berlin; 2025-08-26: max gap 3.0 min, resumes 2025-08-26 00:52:00+02:00 Berlin; 2025-08-27: max gap 13.0 min, resumes 2025-08-27 00:21:00+02:00 Berlin; 2025-08-28: max gap 5.0 min, resumes 2025-08-28 02:15:00+02:00 Berlin; 2025-08-29: max gap 7.0 min, resumes 2025-08-29 00:44:00+02:00 Berlin; 2025-09-01: max gap 6.0 min, resumes 2025-09-01 02:24:00+02:00 Berlin; 2025-09-02: max gap 2.0 min, resumes 2025-09-02 00:24:00+02:00 Berlin; 2025-09-03: max gap 3.0 min, resumes 2025-09-03 01:19:00+02:00 Berlin; 2025-09-04: max gap 2.0 min, resumes 2025-09-04 00:54:00+02:00 Berlin; 2025-09-05: max gap 7.0 min, resumes 2025-09-05 00:50:00+02:00 Berlin; 2025-09-08: max gap 5.0 min, resumes 2025-09-08 02:15:00+02:00 Berlin; 2025-09-09: max gap 6.0 min, resumes 2025-09-09 00:47:00+02:00 Berlin; 2025-09-10: max gap 7.0 min, resumes 2025-09-10 02:15:00+02:00 Berlin; 2025-09-11: max gap 4.0 min, resumes 2025-09-11 00:14:00+02:00 Berlin; 2025-09-12: max gap 5.0 min, resumes 2025-09-12 00:35:00+02:00 Berlin; 2025-09-15: max gap 8.0 min, resumes 2025-09-15 00:38:00+02:00 Berlin; 2025-09-16: max gap 4.0 min, resumes 2025-09-16 02:15:00+02:00 Berlin; 2025-09-17: max gap 5.0 min, resumes 2025-09-17 00:30:00+02:00 Berlin; 2025-09-18: max gap 5.0 min, resumes 2025-09-18 02:15:00+02:00 Berlin; 2025-09-19: max gap 4.0 min, resumes 2025-09-19 00:33:00+02:00 Berlin; 2025-09-22: max gap 4.0 min, resumes 2025-09-22 01:12:00+02:00 Berlin; 2025-09-23: max gap 2.0 min, resumes 2025-09-23 00:39:00+02:00 Berlin; 2025-09-24: max gap 5.0 min, resumes 2025-09-24 00:30:00+02:00 Berlin; 2025-09-25: max gap 3.0 min, resumes 2025-09-25 00:29:00+02:00 Berlin; 2025-09-26: max gap 15.0 min, resumes 2025-09-26 02:15:00+02:00 Berlin; 2025-09-29: max gap 5.0 min, resumes 2025-09-29 02:15:00+02:00 Berlin; 2025-09-30: max gap 3.0 min, resumes 2025-09-30 01:10:00+02:00 Berlin; 2025-10-01: max gap 3.0 min, resumes 2025-10-01 04:35:00+02:00 Berlin; 2025-10-02: max gap 3.0 min, resumes 2025-10-02 00:29:00+02:00 Berlin; 2025-10-03: max gap 2.0 min, resumes 2025-10-03 00:28:00+02:00 Berlin; 2025-10-06: max gap 12.0 min, resumes 2025-10-06 02:25:00+02:00 Berlin; 2025-10-07: max gap 3.0 min, resumes 2025-10-07 00:17:00+02:00 Berlin; 2025-10-08: max gap 3.0 min, resumes 2025-10-08 00:46:00+02:00 Berlin; 2025-10-09: max gap 2.0 min, resumes 2025-10-09 00:45:00+02:00 Berlin; 2025-10-10: max gap 4.0 min, resumes 2025-10-10 00:27:00+02:00 Berlin; 2025-10-13: max gap 3.0 min, resumes 2025-10-13 02:15:00+02:00 Berlin; 2025-10-14: max gap 2.0 min, resumes 2025-10-14 02:15:00+02:00 Berlin; 2025-10-15: max gap 2.0 min, resumes 2025-10-15 02:15:00+02:00 Berlin; 2025-10-16: max gap 2.0 min, resumes 2025-10-16 06:14:00+02:00 Berlin; 2025-10-17: max gap 2.0 min, resumes 2025-10-17 02:15:00+02:00 Berlin; 2025-10-20: max gap 2.0 min, resumes 2025-10-20 02:15:00+02:00 Berlin; 2025-10-21: max gap 2.0 min, resumes 2025-10-21 02:15:00+02:00 Berlin; 2025-10-22: max gap 2.0 min, resumes 2025-10-22 02:15:00+02:00 Berlin; 2025-10-23: max gap 2.0 min, resumes 2025-10-23 02:15:00+02:00 Berlin; 2025-10-24: max gap 3.0 min, resumes 2025-10-24 01:38:00+02:00 Berlin; 2025-10-27: max gap 5.0 min, resumes 2025-10-27 01:35:00+01:00 Berlin; 2025-10-28: max gap 4.0 min, resumes 2025-10-28 01:15:00+01:00 Berlin; 2025-10-29: max gap 4.0 min, resumes 2025-10-29 01:15:00+01:00 Berlin; 2025-10-30: max gap 2.0 min, resumes 2025-10-30 01:15:00+01:00 Berlin; 2025-10-31: max gap 3.0 min, resumes 2025-10-31 01:15:00+01:00 Berlin; 2025-11-03: max gap 2.0 min, resumes 2025-11-03 01:15:00+01:00 Berlin; 2025-11-04: max gap 2.0 min, resumes 2025-11-04 01:15:00+01:00 Berlin; 2025-11-05: max gap 2.0 min, resumes 2025-11-05 01:15:00+01:00 Berlin; 2025-11-06: max gap 2.0 min, resumes 2025-11-06 01:15:00+01:00 Berlin; 2025-11-07: max gap 2.0 min, resumes 2025-11-07 01:15:00+01:00 Berlin; 2025-11-10: max gap 4.0 min, resumes 2025-11-10 01:15:00+01:00 Berlin; 2025-11-11: max gap 2.0 min, resumes 2025-11-11 01:15:00+01:00 Berlin; 2025-11-12: max gap 8.0 min, resumes 2025-11-12 01:15:00+01:00 Berlin; 2025-11-13: max gap 4.0 min, resumes 2025-11-13 04:42:00+01:00 Berlin; 2025-11-14: max gap 2.0 min, resumes 2025-11-14 01:15:00+01:00 Berlin; 2025-11-17: max gap 2.0 min, resumes 2025-11-17 03:37:00+01:00 Berlin; 2025-11-18: max gap 2.0 min, resumes 2025-11-18 01:15:00+01:00 Berlin; 2025-11-20: max gap 2.0 min, resumes 2025-11-20 01:15:00+01:00 Berlin; 2025-11-21: max gap 2.0 min, resumes 2025-11-21 03:47:00+01:00 Berlin; 2025-11-24: max gap 2.0 min, resumes 2025-11-24 01:15:00+01:00 Berlin; 2025-11-25: max gap 2.0 min, resumes 2025-11-25 01:15:00+01:00 Berlin; 2025-11-26: max gap 12.0 min, resumes 2025-11-26 01:15:00+01:00 Berlin; 2025-11-27: max gap 11.0 min, resumes 2025-11-27 01:15:00+01:00 Berlin; 2025-11-28: max gap 18.0 min, resumes 2025-11-28 01:15:00+01:00 Berlin; 2025-12-01: max gap 5.0 min, resumes 2025-12-01 01:38:00+01:00 Berlin; 2025-12-02: max gap 5.0 min, resumes 2025-12-02 01:15:00+01:00 Berlin; 2025-12-03: max gap 4.0 min, resumes 2025-12-03 01:15:00+01:00 Berlin; 2025-12-04: max gap 4.0 min, resumes 2025-12-04 01:15:00+01:00 Berlin; 2025-12-05: max gap 12.0 min, resumes 2025-12-05 00:21:00+01:00 Berlin; 2025-12-08: max gap 4.0 min, resumes 2025-12-08 01:15:00+01:00 Berlin; 2025-12-09: max gap 6.0 min, resumes 2025-12-09 01:15:00+01:00 Berlin; 2025-12-10: max gap 3.0 min, resumes 2025-12-10 00:15:00+01:00 Berlin; 2025-12-11: max gap 2.0 min, resumes 2025-12-11 01:15:00+01:00 Berlin; 2025-12-12: max gap 3.0 min, resumes 2025-12-12 01:15:00+01:00 Berlin; 2025-12-15: max gap 3.0 min, resumes 2025-12-15 01:15:00+01:00 Berlin; 2025-12-16: max gap 2.0 min, resumes 2025-12-16 01:15:00+01:00 Berlin; 2025-12-17: max gap 2.0 min, resumes 2025-12-17 01:15:00+01:00 Berlin; 2025-12-18: max gap 3.0 min, resumes 2025-12-18 01:15:00+01:00 Berlin; 2025-12-19: max gap 2.0 min, resumes 2025-12-19 01:15:00+01:00 Berlin; 2025-12-22: max gap 5.0 min, resumes 2025-12-22 01:15:00+01:00 Berlin; 2025-12-23: max gap 6.0 min, resumes 2025-12-23 00:20:00+01:00 Berlin; 2025-12-24: max gap 3.0 min, resumes 2025-12-24 05:19:00+01:00 Berlin; 2025-12-26: max gap 3.0 min, resumes 2025-12-26 01:42:00+01:00 Berlin; 2025-12-29: max gap 12.0 min, resumes 2025-12-29 01:15:00+01:00 Berlin; 2025-12-30: max gap 4.0 min, resumes 2025-12-30 01:15:00+01:00 Berlin; 2025-12-31: max gap 2.0 min, resumes 2025-12-31 00:56:00+01:00 Berlin; 2026-01-02: max gap 3.0 min, resumes 2026-01-02 00:50:00+01:00 Berlin; 2026-01-05: max gap 2.0 min, resumes 2026-01-05 01:15:00+01:00 Berlin; 2026-01-06: max gap 5.0 min, resumes 2026-01-06 00:55:00+01:00 Berlin; 2026-01-07: max gap 4.0 min, resumes 2026-01-07 01:15:00+01:00 Berlin; 2026-01-08: max gap 4.0 min, resumes 2026-01-08 01:15:00+01:00 Berlin; 2026-01-09: max gap 4.0 min, resumes 2026-01-09 01:15:00+01:00 Berlin; 2026-01-12: max gap 6.0 min, resumes 2026-01-12 01:15:00+01:00 Berlin; 2026-01-13: max gap 3.0 min, resumes 2026-01-13 01:15:00+01:00 Berlin; 2026-01-14: max gap 4.0 min, resumes 2026-01-14 01:15:00+01:00 Berlin; 2026-01-15: max gap 3.0 min, resumes 2026-01-15 01:15:00+01:00 Berlin; 2026-01-16: max gap 6.0 min, resumes 2026-01-16 01:27:00+01:00 Berlin; 2026-01-19: max gap 4.0 min, resumes 2026-01-19 01:15:00+01:00 Berlin; 2026-01-20: max gap 5.0 min, resumes 2026-01-20 01:15:00+01:00 Berlin; 2026-01-21: max gap 2.0 min, resumes 2026-01-21 01:15:00+01:00 Berlin; 2026-01-22: max gap 3.0 min, resumes 2026-01-22 03:13:00+01:00 Berlin; 2026-01-23: max gap 2.0 min, resumes 2026-01-23 01:15:00+01:00 Berlin; 2026-01-27: max gap 5.0 min, resumes 2026-01-27 01:15:00+01:00 Berlin; 2026-01-28: max gap 4.0 min, resumes 2026-01-28 01:15:00+01:00 Berlin; 2026-01-29: max gap 3.0 min, resumes 2026-01-29 01:53:00+01:00 Berlin; 2026-01-30: max gap 2.0 min, resumes 2026-01-30 04:32:00+01:00 Berlin; 2026-02-03: max gap 4.0 min, resumes 2026-02-03 01:15:00+01:00 Berlin; 2026-02-04: max gap 3.0 min, resumes 2026-02-04 01:15:00+01:00 Berlin; 2026-02-05: max gap 2.0 min, resumes 2026-02-05 02:49:00+01:00 Berlin; 2026-02-06: max gap 3.0 min, resumes 2026-02-06 01:15:00+01:00 Berlin; 2026-02-09: max gap 2.0 min, resumes 2026-02-09 01:15:00+01:00 Berlin; 2026-02-10: max gap 4.0 min, resumes 2026-02-10 03:24:00+01:00 Berlin; 2026-02-11: max gap 4.0 min, resumes 2026-02-11 01:15:00+01:00 Berlin; 2026-02-12: max gap 2.0 min, resumes 2026-02-12 01:15:00+01:00 Berlin; 2026-02-13: max gap 2.0 min, resumes 2026-02-13 01:15:00+01:00 Berlin; 2026-02-16: max gap 9.0 min, resumes 2026-02-16 01:15:00+01:00 Berlin; 2026-02-17: max gap 2.0 min, resumes 2026-02-17 01:15:00+01:00 Berlin; 2026-02-18: max gap 3.0 min, resumes 2026-02-18 01:15:00+01:00 Berlin; 2026-02-19: max gap 7.0 min, resumes 2026-02-19 01:15:00+01:00 Berlin; 2026-02-20: max gap 7.0 min, resumes 2026-02-20 01:45:00+01:00 Berlin; 2026-02-23: max gap 3.0 min, resumes 2026-02-23 01:15:00+01:00 Berlin; 2026-02-24: max gap 4.0 min, resumes 2026-02-24 01:15:00+01:00 Berlin; 2026-02-25: max gap 4.0 min, resumes 2026-02-25 01:15:00+01:00 Berlin; 2026-02-26: max gap 2.0 min, resumes 2026-02-26 01:15:00+01:00 Berlin; 2026-02-27: max gap 2.0 min, resumes 2026-02-27 04:08:00+01:00 Berlin; 2026-03-02: max gap 2.0 min, resumes 2026-03-02 01:15:00+01:00 Berlin; 2026-03-03: max gap 2.0 min, resumes 2026-03-03 01:15:00+01:00 Berlin; 2026-03-04: max gap 2.0 min, resumes 2026-03-04 01:15:00+01:00 Berlin; 2026-03-05: max gap 2.0 min, resumes 2026-03-05 01:15:00+01:00 Berlin; 2026-03-06: max gap 2.0 min, resumes 2026-03-06 01:15:00+01:00 Berlin; 2026-03-09: max gap 4.0 min, resumes 2026-03-09 01:17:00+01:00 Berlin; 2026-03-10: max gap 2.0 min, resumes 2026-03-10 01:51:00+01:00 Berlin; 2026-03-11: max gap 2.0 min, resumes 2026-03-11 01:15:00+01:00 Berlin; 2026-03-12: max gap 2.0 min, resumes 2026-03-12 01:15:00+01:00 Berlin; 2026-03-13: max gap 2.0 min, resumes 2026-03-13 01:15:00+01:00 Berlin; 2026-03-16: max gap 2.0 min, resumes 2026-03-16 01:15:00+01:00 Berlin; 2026-03-17: max gap 2.0 min, resumes 2026-03-17 21:42:00+01:00 Berlin; 2026-03-18: max gap 2.0 min, resumes 2026-03-18 01:15:00+01:00 Berlin; 2026-03-19: max gap 2.0 min, resumes 2026-03-19 01:15:00+01:00 Berlin; 2026-03-20: max gap 2.0 min, resumes 2026-03-20 01:15:00+01:00 Berlin; 2026-03-23: max gap 7.0 min, resumes 2026-03-23 12:12:00+01:00 Berlin; 2026-03-24: max gap 2.0 min, resumes 2026-03-24 01:15:00+01:00 Berlin; 2026-03-27: max gap 2.0 min, resumes 2026-03-27 01:15:00+01:00 Berlin; 2026-03-30: max gap 2.0 min, resumes 2026-03-30 02:15:00+02:00 Berlin; 2026-04-01: max gap 2.0 min, resumes 2026-04-01 02:15:00+02:00 Berlin; 2026-04-02: max gap 2.0 min, resumes 2026-04-02 02:15:00+02:00 Berlin; 2026-04-08: max gap 7.0 min, resumes 2026-04-08 02:20:00+02:00 Berlin; 2026-04-09: max gap 2.0 min, resumes 2026-04-09 02:15:00+02:00 Berlin; 2026-04-10: max gap 26.0 min, resumes 2026-04-10 02:15:00+02:00 Berlin; 2026-04-13: max gap 2.0 min, resumes 2026-04-13 02:15:00+02:00 Berlin; 2026-04-14: max gap 3.0 min, resumes 2026-04-14 00:28:00+02:00 Berlin; 2026-04-15: max gap 2.0 min, resumes 2026-04-15 02:15:00+02:00 Berlin; 2026-04-16: max gap 2.0 min, resumes 2026-04-16 00:54:00+02:00 Berlin; 2026-04-17: max gap 2.0 min, resumes 2026-04-17 02:15:00+02:00 Berlin; 2026-04-20: max gap 6.0 min, resumes 2026-04-20 02:19:00+02:00 Berlin; 2026-04-21: max gap 2.0 min, resumes 2026-04-21 01:26:00+02:00 Berlin; 2026-04-22: max gap 2.0 min, resumes 2026-04-22 02:15:00+02:00 Berlin; 2026-04-23: max gap 2.0 min, resumes 2026-04-23 01:27:00+02:00 Berlin; 2026-04-24: max gap 2.0 min, resumes 2026-04-24 02:15:00+02:00 Berlin; 2026-04-28: max gap 2.0 min, resumes 2026-04-28 02:15:00+02:00 Berlin; 2026-04-29: max gap 2.0 min, resumes 2026-04-29 01:00:00+02:00 Berlin; 2026-04-30: max gap 2.0 min, resumes 2026-04-30 02:15:00+02:00 Berlin; 2026-05-01: max gap 2.0 min, resumes 2026-05-01 03:59:00+02:00 Berlin; 2026-05-04: max gap 2.0 min, resumes 2026-05-04 02:15:00+02:00 Berlin; 2026-05-05: max gap 2.0 min, resumes 2026-05-05 01:27:00+02:00 Berlin; 2026-05-06: max gap 2.0 min, resumes 2026-05-06 02:15:00+02:00 Berlin; 2026-05-07: max gap 2.0 min, resumes 2026-05-07 02:15:00+02:00 Berlin; 2026-05-08: max gap 2.0 min, resumes 2026-05-08 02:15:00+02:00 Berlin; 2026-05-11: max gap 2.0 min, resumes 2026-05-11 02:15:00+02:00 Berlin; 2026-05-12: max gap 2.0 min, resumes 2026-05-12 00:43:00+02:00 Berlin; 2026-05-13: max gap 2.0 min, resumes 2026-05-13 02:15:00+02:00 Berlin; 2026-05-14: max gap 2.0 min, resumes 2026-05-14 02:15:00+02:00 Berlin; 2026-05-15: max gap 2.0 min, resumes 2026-05-15 01:24:00+02:00 Berlin; 2026-05-19: max gap 2.0 min, resumes 2026-05-19 02:15:00+02:00 Berlin; 2026-05-21: max gap 2.0 min, resumes 2026-05-21 02:15:00+02:00 Berlin; 2026-05-22: max gap 2.0 min, resumes 2026-05-22 02:15:00+02:00 Berlin; 2026-05-25: max gap 4.0 min, resumes 2026-05-25 02:15:00+02:00 Berlin; 2026-05-26: max gap 2.0 min, resumes 2026-05-26 02:15:00+02:00 Berlin; 2026-05-27: max gap 2.0 min, resumes 2026-05-27 02:15:00+02:00 Berlin; 2026-05-28: max gap 2.0 min, resumes 2026-05-28 02:15:00+02:00 Berlin; 2026-05-29: max gap 43.0 min, resumes 2026-05-29 01:29:00+02:00 Berlin; 2026-06-01: max gap 2.0 min, resumes 2026-06-01 02:15:00+02:00 Berlin; 2026-06-03: max gap 2.0 min, resumes 2026-06-03 06:06:00+02:00 Berlin; 2026-06-04: max gap 2.0 min, resumes 2026-06-04 02:59:00+02:00 Berlin; 2026-06-05: max gap 2.0 min, resumes 2026-06-05 02:15:00+02:00 Berlin; 2026-06-08: max gap 14.0 min, resumes 2026-06-08 02:15:00+02:00 Berlin; 2026-06-09: max gap 20.0 min, resumes 2026-06-09 10:00:00+02:00 Berlin; 2026-06-10: max gap 2.0 min, resumes 2026-06-10 02:15:00+02:00 Berlin; 2026-06-12: max gap 2.0 min, resumes 2026-06-12 02:15:00+02:00 Berlin; 2026-06-15: max gap 2.0 min, resumes 2026-06-15 04:06:00+02:00 Berlin; 2026-06-16: max gap 4.0 min, resumes 2026-06-16 04:19:00+02:00 Berlin; 2026-06-17: max gap 22.0 min, resumes 2026-06-17 02:15:00+02:00 Berlin; 2026-06-18: max gap 3.0 min, resumes 2026-06-18 04:56:00+02:00 Berlin; 2026-06-19: max gap 5.0 min, resumes 2026-06-19 03:29:00+02:00 Berlin; 2026-06-22: max gap 2.0 min, resumes 2026-06-22 04:53:00+02:00 Berlin; 2026-06-30: max gap 2.0 min, resumes 2026-06-30 05:59:00+02:00 Berlin; 2026-07-02: max gap 3.0 min, resumes 2026-07-02 02:15:00+02:00 Berlin; 2026-07-03: max gap 3.0 min, resumes 2026-07-03 05:05:00+02:00 Berlin; 2026-07-06: max gap 2.0 min, resumes 2026-07-06 02:42:00+02:00 Berlin; 2026-07-07: max gap 3.0 min, resumes 2026-07-07 04:55:00+02:00 Berlin; 2026-07-08: max gap 3.0 min, resumes 2026-07-08 04:25:00+02:00 Berlin; 2026-07-10: max gap 2.0 min, resumes 2026-07-10 02:47:00+02:00 Berlin; 2026-07-14: max gap 2.0 min, resumes 2026-07-14 02:15:00+02:00 Berlin; 2026-07-15: max gap 3.0 min, resumes 2026-07-15 03:44:00+02:00 Berlin; 2026-07-16: max gap 2.0 min, resumes 2026-07-16 02:15:00+02:00 Berlin; 2026-07-17: max gap 3.0 min, resumes 2026-07-17 02:15:00+02:00 Berlin; 2026-07-20: max gap 24.0 min, resumes 2026-07-20 04:25:00+02:00 Berlin; 2026-07-21: max gap 2.0 min, resumes 2026-07-21 00:57:00+02:00 Berlin; 2026-07-22: max gap 2.0 min, resumes 2026-07-22 02:15:00+02:00 Berlin; 2026-07-23: max gap 2.0 min, resumes 2026-07-23 02:15:00+02:00 Berlin; 2026-07-24: max gap 2.0 min, resumes 2026-07-24 02:15:00+02:00 Berlin; 2026-07-27: max gap 2.0 min, resumes 2026-07-27 02:15:00+02:00 Berlin; 2026-07-29: max gap 2.0 min, resumes 2026-07-29 04:45:00+02:00 Berlin; 2026-07-30: max gap 2.0 min, resumes 2026-07-30 03:29:00+02:00 Berlin; 2026-07-31: max gap 2.0 min, resumes 2026-07-31 02:15:00+02:00 Berlin; 2026-08-03: max gap 5.0 min, resumes 2026-08-03 04:00:00+02:00 Berlin; 2026-08-04: max gap 3.0 min, resumes 2026-08-04 02:15:00+02:00 Berlin; 2026-08-05: max gap 4.0 min, resumes 2026-08-05 02:37:00+02:00 Berlin; 2026-08-06: max gap 2.0 min, resumes 2026-08-06 02:15:00+02:00 Berlin; 2026-08-07: max gap 2.0 min, resumes 2026-08-07 02:15:00+02:00 Berlin; 2026-08-10: max gap 6.0 min, resumes 2026-08-10 02:15:00+02:00 Berlin; 2026-08-11: max gap 3.0 min, resumes 2026-08-11 00:48:00+02:00 Berlin; 2026-08-12: max gap 4.0 min, resumes 2026-08-12 00:29:00+02:00 Berlin; 2026-08-13: max gap 5.0 min, resumes 2026-08-13 01:22:00+02:00 Berlin; 2026-08-14: max gap 5.0 min, resumes 2026-08-14 00:38:00+02:00 Berlin; 2026-08-17: max gap 5.0 min, resumes 2026-08-17 00:24:00+02:00 Berlin; 2026-08-18: max gap 5.0 min, resumes 2026-08-18 01:09:00+02:00 Berlin; 2026-08-19: max gap 2.0 min, resumes 2026-08-19 02:15:00+02:00 Berlin; 2026-08-20: max gap 2.0 min, resumes 2026-08-20 00:28:00+02:00 Berlin; 2026-08-21: max gap 6.0 min, resumes 2026-08-21 01:25:00+02:00 Berlin; 2026-08-24: max gap 2.0 min, resumes 2026-08-24 01:13:00+02:00 Berlin; 2026-08-25: max gap 2.0 min, resumes 2026-08-25 00:55:00+02:00 Berlin; 2026-08-26: max gap 4.0 min, resumes 2026-08-26 00:13:00+02:00 Berlin; 2026-08-27: max gap 3.0 min, resumes 2026-08-27 01:37:00+02:00 Berlin; 2026-08-28: max gap 2.0 min, resumes 2026-08-28 01:20:00+02:00 Berlin; 2026-08-31: max gap 2.0 min, resumes 2026-08-31 05:39:00+02:00 Berlin; 2026-09-01: max gap 3.0 min, resumes 2026-09-01 00:23:00+02:00 Berlin; 2026-09-02: max gap 2.0 min, resumes 2026-09-02 01:42:00+02:00 Berlin; 2026-09-03: max gap 3.0 min, resumes 2026-09-03 00:55:00+02:00 Berlin; 2026-09-04: max gap 3.0 min, resumes 2026-09-04 00:23:00+02:00 Berlin; 2026-09-07: max gap 7.0 min, resumes 2026-09-07 00:29:00+02:00 Berlin; 2026-09-08: max gap 2.0 min, resumes 2026-09-08 01:30:00+02:00 Berlin; 2026-09-09: max gap 3.0 min, resumes 2026-09-09 00:42:00+02:00 Berlin; 2026-09-10: max gap 2.0 min, resumes 2026-09-10 00:20:00+02:00 Berlin; 2026-09-11: max gap 5.0 min, resumes 2026-09-11 02:15:00+02:00 Berlin; 2026-09-14: max gap 2.0 min, resumes 2026-09-14 01:21:00+02:00 Berlin; 2026-09-15: max gap 2.0 min, resumes 2026-09-15 00:49:00+02:00 Berlin; 2026-09-16: max gap 2.0 min, resumes 2026-09-16 00:50:00+02:00 Berlin; 2026-09-17: max gap 2.0 min, resumes 2026-09-17 02:15:00+02:00 Berlin; 2026-09-18: max gap 2.0 min, resumes 2026-09-18 00:36:00+02:00 Berlin; 2026-09-21: max gap 2.0 min, resumes 2026-09-21 01:21:00+02:00 Berlin; 2026-09-22: max gap 2.0 min, resumes 2026-09-22 02:15:00+02:00 Berlin; 2026-09-23: max gap 2.0 min, resumes 2026-09-23 01:19:00+02:00 Berlin; 2026-09-24: max gap 2.0 min, resumes 2026-09-24 00:15:00+02:00 Berlin; 2026-09-25: max gap 2.0 min, resumes 2026-09-25 02:15:00+02:00 Berlin; 2026-09-28: max gap 2.0 min, resumes 2026-09-28 02:15:00+02:00 Berlin; 2026-09-30: max gap 2.0 min, resumes 2026-09-30 02:15:00+02:00 Berlin; 2026-10-01: max gap 2.0 min, resumes 2026-10-01 02:15:00+02:00 Berlin; 2026-10-05: max gap 2.0 min, resumes 2026-10-05 02:15:00+02:00 Berlin; 2026-10-06: max gap 2.0 min, resumes 2026-10-06 00:26:00+02:00 Berlin; 2026-10-07: max gap 3.0 min, resumes 2026-10-07 00:23:00+02:00 Berlin; 2026-10-08: max gap 2.0 min, resumes 2026-10-08 00:19:00+02:00 Berlin; 2026-10-09: max gap 2.0 min, resumes 2026-10-09 02:15:00+02:00 Berlin; 2026-10-12: max gap 2.0 min, resumes 2026-10-12 02:15:00+02:00 Berlin; 2026-10-14: max gap 2.0 min, resumes 2026-10-14 00:20:00+02:00 Berlin; 2026-10-15: max gap 2.0 min, resumes 2026-10-15 02:15:00+02:00 Berlin; 2026-10-16: max gap 2.0 min, resumes 2026-10-16 02:15:00+02:00 Berlin; 2026-10-19: max gap 5.0 min, resumes 2026-10-19 02:15:00+02:00 Berlin; 2026-10-20: max gap 2.0 min, resumes 2026-10-20 17:14:00+02:00 Berlin; 2026-10-21: max gap 2.0 min, resumes 2026-10-21 02:15:00+02:00 Berlin; 2026-10-22: max gap 2.0 min, resumes 2026-10-22 02:15:00+02:00 Berlin; 2026-10-23: max gap 2.0 min, resumes 2026-10-23 02:15:00+02:00 Berlin; 2026-10-26: max gap 2.0 min, resumes 2026-10-26 01:15:00+01:00 Berlin; 2026-10-27: max gap 2.0 min, resumes 2026-10-27 01:15:00+01:00 Berlin; 2026-10-28: max gap 2.0 min, resumes 2026-10-28 01:15:00+01:00 Berlin; 2026-10-29: max gap 2.0 min, resumes 2026-10-29 01:15:00+01:00 Berlin; 2026-10-30: max gap 2.0 min, resumes 2026-10-30 01:15:00+01:00 Berlin; 2026-11-04: max gap 2.0 min, resumes 2026-11-04 01:15:00+01:00 Berlin; 2026-11-05: max gap 2.0 min, resumes 2026-11-05 01:15:00+01:00 Berlin; 2026-11-09: max gap 2.0 min, resumes 2026-11-09 01:15:00+01:00 Berlin; 2026-11-10: max gap 2.0 min, resumes 2026-11-10 01:15:00+01:00 Berlin; 2026-11-11: max gap 2.0 min, resumes 2026-11-11 01:15:00+01:00 Berlin; 2026-11-13: max gap 2.0 min, resumes 2026-11-13 01:15:00+01:00 Berlin; 2026-11-16: max gap 2.0 min, resumes 2026-11-16 01:00:00+01:00 Berlin; 2026-11-17: max gap 2.0 min, resumes 2026-11-17 01:00:00+01:00 Berlin; 2026-11-18: max gap 2.0 min, resumes 2026-11-18 01:00:00+01:00 Berlin; 2026-11-19: max gap 2.0 min, resumes 2026-11-19 01:00:00+01:00 Berlin; 2026-11-20: max gap 2.0 min, resumes 2026-11-20 01:00:00+01:00 Berlin. Every session also omits the late-evening broker maintenance hour around 23:00 Berlin: on most dates it falls exactly on the date-group boundary (22:59 -> next-day 00:00 Berlin, so it does not appear as an intra-day gap), and on 2026-10-26..29 it fell at 22:00-23:00 Berlin inside the day (the 61-minute gaps above) - benign either way: it lies after the 17:30 Berlin EOD evaluation and far outside the 09:00-12:00 operating window. The isolated 4-minute gaps (incl. 2026-09-04) are handled below; full per-day detail is in the JSON.
- **2026-09-04 gap:** baseline-study note (original npy cache only, not applicable to this imported dataset); see the generic intraday gap scan above
- DST/session alignment: {'7': 296, '8': 213} - 7 = CEST (before the 2026-10-25 transition), 8 = CET (after) - both offsets appear, confirming DST-correct session alignment; no day sits outside these two.
- No missing price is interpolated anywhere; incomplete days are gate-excluded (JSON lists them).
- Volume caveat: MT5 tick volume is NOT exchange-traded volume; all volume-profile and VWAP results are proxies built from broker tick volume.

## 3. Accounting reconciliation

| experiment | independent events | pooled rows | rows per target | inflation factor |
|---|---:|---:|---|---:|
| S1_baseline | 502 | 1506 | {'1.0': 502, '1.5': 502, '2.0': 502} | 3.0 |
| S2_liquidity_continuation | 87 | 261 | {'1.0': 87, '1.5': 87, '2.0': 87} | 3.0 |
| S2_liquidity_reversal | 458 | 1374 | {'1.0': 458, '1.5': 458, '2.0': 458} | 3.0 |
| S3_vwap_continuation | 202 | 606 | {'1.0': 202, '1.5': 202, '2.0': 202} | 3.0 |
| S3_vwap_reversal | 242 | 726 | {'1.0': 242, '1.5': 242, '2.0': 242} | 3.0 |
| S3_vwap_or_anchored_continuation | 231 | 693 | {'1.0': 231, '1.5': 231, '2.0': 231} | 3.0 |
| S3_vwap_or_anchored_reversal | 248 | 744 | {'1.0': 248, '1.5': 248, '2.0': 248} | 3.0 |
| S4_volume_profile_continuation | 119 | 357 | {'1.0': 119, '1.5': 119, '2.0': 119} | 3.0 |
| S4_volume_profile_reversal | 202 | 606 | {'1.0': 202, '1.5': 202, '2.0': 202} | 3.0 |
| S5_momentum_continuation | 318 | 954 | {'1.0': 318, '1.5': 318, '2.0': 318} | 3.0 |
| S5_exhaustion_reversal | 184 | 552 | {'1.0': 184, '1.5': 184, '2.0': 184} | 3.0 |

All statistics use per-target-multiple rows; pooled rows exist only to verify the 3x identity.

## 4. The five experiments (primary OR 09:00-09:15; 1.5R target shown; 1R/2R rows in the JSON)

### S1 - ORB baseline (control)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 502 | 502 | 0.376 (0.335, 0.42) | -0.974 (-1.083, -0.865) | 0.183 | 491.09 | 0.579 / -1.912 | 9.99 / 10.07 |
| development | 250 | 250 | 0.42 (0.36, 0.482) | -0.859 (-1.009, -0.707) | 0.216 | 216.64 | 0.563 / -1.888 | 10.12 / 8.22 |
| validation | 126 | 126 | 0.317 (0.243, 0.403) | -1.12 (-1.331, -0.91) | 0.146 | 141.66 | 0.605 / -1.923 | 9.39 / 12.41 |
| out_of_sample | 126 | 126 | 0.349 (0.272, 0.436) | -1.058 (-1.27, -0.841) | 0.164 | 134.79 | 0.592 / -1.943 | 9.89 / 11.61 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.061 | -0.129 |
| optimistic | 2.5 | 2.52 | -0.32 | -0.393 |
| snapshot | 8.8 | 8.82 | -0.974 | -1.058 |
| stressed | 12.0 | 12.02 | -1.306 | -1.396 |
| pessimistic | 15.0 | 15.02 | -1.618 | -1.712 |

Concentration: top-1 event = 0.005 of positive gross R; top-3 = 0.016. Top events: [{'date': '2026-03-27', 'gross_R': 1.5}, {'date': '2026-03-24', 'gross_R': 1.5}, {'date': '2026-10-05', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=502 exp=-0.974; OOS n=126 exp=-1.058 (1.5R, snapshot costs).

### S2-A - ORB + liquidity sweep (continuation confirmation)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 87 | 87 | 0.322 (0.233, 0.426) | -1.128 (-1.359, -0.886) | 0.139 | 98.63 | 0.567 / -1.932 | 11.61 / 11.7 |
| development | 32 | 32 | 0.406 (0.255, 0.577) | -0.937 (-1.342, -0.508) | 0.192 | 31.05 | 0.549 / -1.954 | 11.64 / 6.29 |
| validation | 23 | 23 | 0.261 (0.125, 0.465) | -1.248 (-1.675, -0.757) | 0.104 | 27.57 | 0.557 / -1.886 | 11.93 / 13.16 |
| out_of_sample | 32 | 32 | 0.281 (0.156, 0.454) | -1.232 (-1.63, -0.807) | 0.12 | 37.44 | 0.599 / -1.949 | 9.91 / 14.4 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.198 | -0.299 |
| optimistic | 2.5 | 2.52 | -0.462 | -0.564 |
| snapshot | 8.8 | 8.82 | -1.128 | -1.232 |
| stressed | 12.0 | 12.02 | -1.466 | -1.572 |
| pessimistic | 15.0 | 15.02 | -1.783 | -1.89 |

Concentration: top-1 event = 0.036 of positive gross R; top-3 = 0.107. Top events: [{'date': '2026-07-20', 'gross_R': 1.5}, {'date': '2025-10-23', 'gross_R': 1.5}, {'date': '2026-03-11', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=87 exp=-1.128; OOS n=32 exp=-1.232 (1.5R, snapshot costs).

### S2-B - ORB + liquidity (failed-breakout reversal)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 458 | 458 | 0.382 (0.339, 0.427) | -0.44 (-0.549, -0.327) | 0.472 | 204.59 | 1.027 / -1.346 | 2.93 / 3.09 |
| development | 227 | 227 | 0.361 (0.302, 0.426) | -0.48 (-0.631, -0.324) | 0.436 | 112.91 | 1.026 / -1.332 | 2.27 / 2.91 |
| validation | 115 | 115 | 0.391 (0.307, 0.483) | -0.462 (-0.677, -0.233) | 0.456 | 54.41 | 0.989 / -1.396 | 4.48 / 4.17 |
| out_of_sample | 116 | 116 | 0.414 (0.328, 0.505) | -0.338 (-0.551, -0.112) | 0.565 | 42.53 | 1.063 / -1.327 | 3.85 / 2.78 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.049 | 0.039 |
| optimistic | 2.5 | 2.52 | -0.16 | -0.068 |
| snapshot | 8.8 | 8.82 | -0.44 | -0.338 |
| stressed | 12.0 | 12.02 | -0.582 | -0.475 |
| pessimistic | 15.0 | 15.02 | -0.715 | -0.604 |

Concentration: top-1 event = 0.006 of positive gross R; top-3 = 0.018. Top events: [{'date': '2025-04-09', 'gross_R': 1.5}, {'date': '2026-03-05', 'gross_R': 1.5}, {'date': '2025-04-24', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=458 exp=-0.44; OOS n=116 exp=-0.338 (1.5R, snapshot costs).

### S3-A - ORB + session-VWAP rejection (continuation)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 202 | 202 | 0.396 (0.331, 0.465) | -0.869 (-1.036, -0.702) | 0.223 | 174.95 | 0.629 / -1.85 | 6.93 / 7.41 |
| development | 103 | 103 | 0.398 (0.309, 0.495) | -0.889 (-1.123, -0.658) | 0.209 | 93.04 | 0.589 / -1.866 | 7.01 / 6.38 |
| validation | 42 | 42 | 0.357 (0.23, 0.508) | -0.934 (-1.305, -0.56) | 0.199 | 37.74 | 0.65 / -1.815 | 7.54 / 7.58 |
| out_of_sample | 57 | 57 | 0.421 (0.302, 0.55) | -0.783 (-1.119, -0.443) | 0.269 | 43.5 | 0.683 / -1.85 | 6.82 / 8.24 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.012 | 0.051 |
| optimistic | 2.5 | 2.52 | -0.255 | -0.186 |
| snapshot | 8.8 | 8.82 | -0.869 | -0.783 |
| stressed | 12.0 | 12.02 | -1.18 | -1.087 |
| pessimistic | 15.0 | 15.02 | -1.472 | -1.371 |

Concentration: top-1 event = 0.013 of positive gross R; top-3 = 0.038. Top events: [{'date': '2026-04-08', 'gross_R': 1.5}, {'date': '2026-07-13', 'gross_R': 1.5}, {'date': '2025-03-05', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=202 exp=-0.869; OOS n=57 exp=-0.783 (1.5R, snapshot costs).

### S3-B - ORB + session-VWAP cross (reversal)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 242 | 242 | 0.459 (0.397, 0.522) | -0.071 (-0.217, 0.072) | 0.878 | 20.59 | 1.111 / -1.073 | 1.39 / 1.18 |
| development | 119 | 119 | 0.445 (0.359, 0.535) | -0.11 (-0.306, 0.099) | 0.812 | 19.34 | 1.068 / -1.057 | 1.18 / 1.14 |
| validation | 70 | 70 | 0.471 (0.359, 0.587) | -0.033 (-0.315, 0.243) | 0.944 | 11.14 | 1.162 / -1.098 | 1.7 / 1.11 |
| out_of_sample | 53 | 53 | 0.472 (0.344, 0.603) | -0.034 (-0.353, 0.29) | 0.941 | 10.42 | 1.137 / -1.079 | 1.5 / 1.42 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | 0.136 | 0.2 |
| optimistic | 2.5 | 2.52 | 0.077 | 0.134 |
| snapshot | 8.8 | 8.82 | -0.071 | -0.034 |
| stressed | 12.0 | 12.02 | -0.146 | -0.119 |
| pessimistic | 15.0 | 15.02 | -0.217 | -0.199 |

Concentration: top-1 event = 0.01 of positive gross R; top-3 = 0.03. Top events: [{'date': '2025-04-03', 'gross_R': 1.5}, {'date': '2026-03-13', 'gross_R': 1.5}, {'date': '2026-10-01', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=242 exp=-0.071; OOS n=53 exp=-0.034 (1.5R, snapshot costs).

### S3-A' - ORB + OR-anchored VWAP rejection (continuation)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 231 | 231 | 0.416 (0.354, 0.48) | -0.889 (-1.049, -0.731) | 0.212 | 203.78 | 0.576 / -1.93 | 9.54 / 8.07 |
| development | 112 | 112 | 0.455 (0.366, 0.548) | -0.79 (-1.01, -0.556) | 0.247 | 87.59 | 0.568 / -1.925 | 9.37 / 6.04 |
| validation | 62 | 62 | 0.355 (0.247, 0.479) | -1.062 (-1.352, -0.754) | 0.156 | 64.32 | 0.553 / -1.95 | 9.06 / 11.45 |
| out_of_sample | 57 | 57 | 0.404 (0.286, 0.533) | -0.895 (-1.209, -0.576) | 0.217 | 49.99 | 0.615 / -1.916 | 10.85 / 8.24 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | 0.037 | 0.007 |
| optimistic | 2.5 | 2.52 | -0.226 | -0.249 |
| snapshot | 8.8 | 8.82 | -0.889 | -0.895 |
| stressed | 12.0 | 12.02 | -1.225 | -1.222 |
| pessimistic | 15.0 | 15.02 | -1.541 | -1.53 |

Concentration: top-1 event = 0.01 of positive gross R; top-3 = 0.031. Top events: [{'date': '2025-04-10', 'gross_R': 1.5}, {'date': '2026-10-21', 'gross_R': 1.5}, {'date': '2026-10-23', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=231 exp=-0.889; OOS n=57 exp=-0.895 (1.5R, snapshot costs).

### S3-B' - ORB + OR-anchored VWAP cross (reversal)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 248 | 248 | 0.427 (0.367, 0.49) | -0.151 (-0.29, -0.005) | 0.766 | 44.95 | 1.153 / -1.124 | 1.62 / 1.64 |
| development | 128 | 128 | 0.406 (0.325, 0.493) | -0.22 (-0.419, -0.026) | 0.669 | 31.72 | 1.094 / -1.12 | 1.42 / 1.64 |
| validation | 58 | 58 | 0.483 (0.359, 0.608) | -0.011 (-0.314, 0.29) | 0.98 | 9.07 | 1.173 / -1.117 | 2.12 / 1.67 |
| out_of_sample | 62 | 62 | 0.419 (0.305, 0.543) | -0.138 (-0.435, 0.166) | 0.791 | 13.97 | 1.25 / -1.141 | 2.18 / 1.41 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | 0.028 | 0.031 |
| optimistic | 2.5 | 2.52 | -0.023 | -0.017 |
| snapshot | 8.8 | 8.82 | -0.151 | -0.138 |
| stressed | 12.0 | 12.02 | -0.216 | -0.2 |
| pessimistic | 15.0 | 15.02 | -0.277 | -0.258 |

Concentration: top-1 event = 0.01 of positive gross R; top-3 = 0.031. Top events: [{'date': '2025-04-03', 'gross_R': 1.5}, {'date': '2026-11-06', 'gross_R': 1.5}, {'date': '2025-03-11', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=248 exp=-0.151; OOS n=62 exp=-0.138 (1.5R, snapshot costs).

### S4-A - ORB + value-area breakout (continuation)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 119 | 119 | 0.521 (0.432, 0.609) | -0.591 (-0.813, -0.359) | 0.345 | 70.78 | 0.598 / -1.884 | 17.23 / 3.75 |
| development | 66 | 66 | 0.561 (0.441, 0.674) | -0.486 (-0.788, -0.203) | 0.394 | 32.58 | 0.565 / -1.826 | 16.33 / 3.1 |
| validation | 24 | 24 | 0.5 (0.314, 0.686) | -0.612 (-1.149, -0.094) | 0.36 | 16.58 | 0.69 / -1.915 | 16.9 / 4.12 |
| out_of_sample | 29 | 29 | 0.448 (0.284, 0.625) | -0.811 (-1.271, -0.364) | 0.252 | 22.17 | 0.61 / -1.965 | 17.91 / 3.92 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | 0.3 | 0.119 |
| optimistic | 2.5 | 2.52 | 0.047 | -0.145 |
| snapshot | 8.8 | 8.82 | -0.591 | -0.811 |
| stressed | 12.0 | 12.02 | -0.915 | -1.149 |
| pessimistic | 15.0 | 15.02 | -1.218 | -1.465 |

Concentration: top-1 event = 0.016 of positive gross R; top-3 = 0.048. Top events: [{'date': '2026-03-27', 'gross_R': 1.5}, {'date': '2026-10-26', 'gross_R': 1.5}, {'date': '2026-01-29', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=119 exp=-0.591; OOS n=29 exp=-0.811 (1.5R, snapshot costs).

### S4-B - ORB + value-area rejection (reversal)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 202 | 202 | 0.406 (0.341, 0.475) | -0.165 (-0.304, -0.017) | 0.7 | 38.18 | 0.949 / -0.926 | 0.92 / 0.92 |
| development | 91 | 91 | 0.352 (0.261, 0.454) | -0.3 (-0.499, -0.104) | 0.495 | 29.47 | 0.836 / -0.916 | 0.72 / 0.77 |
| validation | 57 | 57 | 0.491 (0.366, 0.617) | -0.036 (-0.327, 0.268) | 0.932 | 9.36 | 1.015 / -1.051 | 1.47 / 1.09 |
| out_of_sample | 54 | 54 | 0.407 (0.287, 0.54) | -0.072 (-0.343, 0.211) | 0.853 | 7.43 | 1.031 / -0.831 | 1.14 / 0.96 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.009 | 0.062 |
| optimistic | 2.5 | 2.52 | -0.053 | 0.024 |
| snapshot | 8.8 | 8.82 | -0.165 | -0.072 |
| stressed | 12.0 | 12.02 | -0.222 | -0.121 |
| pessimistic | 15.0 | 15.02 | -0.275 | -0.167 |

Concentration: top-1 event = 0.017 of positive gross R; top-3 = 0.05. Top events: [{'date': '2025-03-11', 'gross_R': 1.5}, {'date': '2026-03-16', 'gross_R': 1.5}, {'date': '2026-10-20', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=202 exp=-0.165; OOS n=54 exp=-0.072 (1.5R, snapshot costs).

### S5-A - ORB + momentum (non-exhausted breakouts only)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 318 | 318 | 0.387 (0.335, 0.441) | -1.021 (-1.161, -0.886) | 0.162 | 325.53 | 0.512 / -1.987 | 11.11 / 10.7 |
| development | 150 | 150 | 0.467 (0.389, 0.546) | -0.822 (-1.02, -0.617) | 0.225 | 124.38 | 0.513 / -1.99 | 12.17 / 8.66 |
| validation | 75 | 75 | 0.307 (0.214, 0.418) | -1.222 (-1.49, -0.95) | 0.116 | 90.64 | 0.523 / -1.994 | 10.27 / 13.31 |
| out_of_sample | 93 | 93 | 0.323 (0.236, 0.423) | -1.178 (-1.405, -0.94) | 0.12 | 111.06 | 0.5 / -1.977 | 10.57 / 13.75 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.035 | -0.196 |
| optimistic | 2.5 | 2.52 | -0.315 | -0.475 |
| snapshot | 8.8 | 8.82 | -1.021 | -1.178 |
| stressed | 12.0 | 12.02 | -1.379 | -1.535 |
| pessimistic | 15.0 | 15.02 | -1.715 | -1.87 |

Concentration: top-1 event = 0.008 of positive gross R; top-3 = 0.024. Top events: [{'date': '2026-03-11', 'gross_R': 1.5}, {'date': '2025-04-14', 'gross_R': 1.5}, {'date': '2025-06-11', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=318 exp=-1.021; OOS n=93 exp=-1.178 (1.5R, snapshot costs).

### S5-B - ORB + exhaustion (reversal on exhausted breakouts)

| cohort | independent events | trades (1.5R) | win rate [CI] | expectancy R [CI] | PF | maxDD R | avg win/loss | MFE/MAE med |
|---|---:|---:|---:|---:|---:|---:|---|---|
| all | 184 | 184 | 0.391 (0.324, 0.463) | -1.009 (-1.191, -0.823) | 0.167 | 183.68 | 0.516 / -1.989 | 12.31 / 10.4 |
| development | 100 | 100 | 0.4 (0.309, 0.498) | -0.99 (-1.219, -0.737) | 0.17 | 97.97 | 0.506 / -1.987 | 11.7 / 10.4 |
| validation | 51 | 51 | 0.392 (0.27, 0.529) | -0.994 (-1.31, -0.659) | 0.176 | 48.71 | 0.542 / -1.986 | 11.71 / 10.04 |
| out_of_sample | 33 | 33 | 0.364 (0.222, 0.534) | -1.091 (-1.472, -0.707) | 0.144 | 33.99 | 0.504 / -2.002 | 13.39 / 12.04 |

Cost sensitivity (expectancy R at the 1.5R target):
| scenario | spread pts | round-trip cost pts | exp R (all) | exp R (OOS) |
|---|---:|---:|---:|---:|
| zero | 0.0 | 0.02 | -0.024 | -0.093 |
| optimistic | 2.5 | 2.52 | -0.304 | -0.377 |
| snapshot | 8.8 | 8.82 | -1.009 | -1.091 |
| stressed | 12.0 | 12.02 | -1.367 | -1.454 |
| pessimistic | 15.0 | 15.02 | -1.703 | -1.794 |

Concentration: top-1 event = 0.014 of positive gross R; top-3 = 0.042. Top events: [{'date': '2025-12-03', 'gross_R': 1.5}, {'date': '2026-03-06', 'gross_R': 1.5}, {'date': '2025-09-10', 'gross_R': 1.5}].

Exclusion sensitivity (2026-09-04 dropped): all n=184 exp=-1.009; OOS n=33 exp=-1.091 (1.5R, snapshot costs).

Continuation and reversal variants are reported separately throughout; they are never pooled.

## 5. Secondary opening-range experiments (baseline strategy only)

| variant | label | independent events (all) | OOS events | OOS exp R (1.5R) | OOS PF | verdict |
|---|---|---:|---:|---:|---:|---|
| or5_0900 | [SECONDARY: 5-min OR 09:00-09:05] baseline | 508 | 128 | -0.882 | 0.205 | reported |
| or30_0900 | [SECONDARY: 30-min OR 09:00-09:30] baseline | 482 | 123 | -0.819 | 0.235 | reported |
| or15_0800 | [SECONDARY: Frankfurt-open 08:00-08:15 Berlin] baseline | 506 | 127 | -0.982 | 0.179 | reported |

Secondary sensitivity research only; never merged with the primary experiment.

## 6. Event overlap across experiments (information multiplicity)

- S1_baseline & S2_liquidity_continuation: 87 shared event dates
- S1_baseline & S2_liquidity_reversal: 458 shared event dates
- S1_baseline & S3_vwap_continuation: 202 shared event dates
- S1_baseline & S3_vwap_or_anchored_continuation: 231 shared event dates
- S1_baseline & S3_vwap_or_anchored_reversal: 248 shared event dates
- S1_baseline & S3_vwap_reversal: 242 shared event dates
- S1_baseline & S4_volume_profile_continuation: 119 shared event dates
- S1_baseline & S4_volume_profile_reversal: 202 shared event dates
- S1_baseline & S5_exhaustion_reversal: 184 shared event dates
- S1_baseline & S5_momentum_continuation: 318 shared event dates

## 7. Final comparison (1.5R target, snapshot costs, OOS cohort)

| Experiment | Independent events | OOS expectancy | OOS PF | Max DD | Cost sensitivity | Evidence quality |
|---|---:|---:|---:|---:|---|---|
| S1_baseline | 502 | -1.058 | 0.164 | 134.79 | -1.003 | consistent NEGATIVE across cohorts (small n) |
| S2_liquidity_continuation | 87 | -1.232 | 0.12 | 37.44 | -1.008 | consistent NEGATIVE across cohorts (small n) |
| S2_liquidity_reversal | 458 | -0.338 | 0.565 | 42.53 | -0.407 | consistent NEGATIVE across cohorts (small n) |
| S3_vwap_continuation | 202 | -0.783 | 0.269 | 43.5 | -0.901 | consistent NEGATIVE across cohorts (small n) |
| S3_vwap_reversal | 242 | -0.034 | 0.941 | 10.42 | -0.253 | weak - OOS CI spans 0 |
| S3_vwap_or_anchored_continuation | 231 | -0.895 | 0.217 | 49.99 | -0.973 | consistent NEGATIVE across cohorts (small n) |
| S3_vwap_or_anchored_reversal | 248 | -0.138 | 0.791 | 13.97 | -0.183 | weak - OOS CI spans 0 |
| S4_volume_profile_continuation | 119 | -0.811 | 0.252 | 22.17 | -1.004 | consistent NEGATIVE across cohorts (small n) |
| S4_volume_profile_reversal | 202 | -0.072 | 0.853 | 7.43 | -0.145 | weak - OOS CI spans 0 |
| S5_momentum_continuation | 318 | -1.178 | 0.12 | 111.06 | -1.06 | consistent NEGATIVE across cohorts (small n) |
| S5_exhaustion_reversal | 184 | -1.091 | 0.144 | 33.99 | -1.077 | consistent NEGATIVE across cohorts (small n) |

Cost sensitivity = OOS expectancy(stressed 12.0-pt spread) - OOS expectancy(optimistic 2.5-pt spread), in R. Commission is unverified and would shift every row further down.

## 8. Answers

1. **Does ORB alone show evidence of an edge?** OOS expectancy -1.058 R (n=126, 95% CI [-1.27, -0.841], PF 0.164; scenario expectancy R: zero -0.129, optimistic -0.393, snapshot -1.058, pessimistic -1.712). The 95% OOS CI is entirely negative and excludes zero: net of costs, ORB alone shows no positive edge, and none of the zero-to-pessimistic cost scenarios rescues it.
2. **Which additional feature improves results relative to ORB alone?** OOS deltas vs baseline (1.5R): S2_liquidity_continuation -0.174, S2_liquidity_reversal 0.72, S3_vwap_continuation 0.275, S3_vwap_reversal 1.024, S3_vwap_or_anchored_continuation 0.163, S3_vwap_or_anchored_reversal 0.92, S4_volume_profile_continuation 0.247, S4_volume_profile_reversal 0.986, S5_momentum_continuation -0.12, S5_exhaustion_reversal -0.033. Given the CIs, apparent improvements are within noise; no claim is made.
3. **Which feature improves consistently across chronological cohorts?** Sign-consistent across dev/val/OOS at the headline target - positive: none; negative: S1_baseline, S2_liquidity_continuation, S2_liquidity_reversal, S3_vwap_continuation, S3_vwap_or_anchored_continuation, S4_volume_profile_continuation, S5_momentum_continuation, S5_exhaustion_reversal. No feature improves results in a positive direction consistently; where consistency exists it is negative.
4. **Which feature adds information beyond what the others already describe?** The continuation variants share most of their event dates with the baseline (they are the same breakouts, filtered), so they re-describe the same information. The reversal variants condition on a different event (failed breakouts) and are informationally distinct, but their samples are too small to demonstrate incremental value.
5. **Most robust to costs:** overall: S4_volume_profile_reversal (stressed-minus-optimistic delta = -0.145 R, only 54 OOS events); among variants with >= 10 OOS events: S4_volume_profile_reversal (stressed-minus-optimistic delta = -0.145 R, only 54 OOS events). Every variant degrades materially as spread widens and commission is unverified, so 'most robust' here is relative only, not an endorsement.
6. **Are results concentrated in a few unusually profitable events?** S1_baseline: top1 0.005, top3 0.016; S2_liquidity_continuation: top1 0.036, top3 0.107; S2_liquidity_reversal: top1 0.006, top3 0.018; S3_vwap_continuation: top1 0.013, top3 0.038; S3_vwap_reversal: top1 0.01, top3 0.03; S3_vwap_or_anchored_continuation: top1 0.01, top3 0.031; S3_vwap_or_anchored_reversal: top1 0.01, top3 0.031; S4_volume_profile_continuation: top1 0.016, top3 0.048; S4_volume_profile_reversal: top1 0.017, top3 0.05; S5_momentum_continuation: top1 0.008, top3 0.024; S5_exhaustion_reversal: top1 0.014, top3 0.042. With samples this small a single day can dominate a variant's expectancy.
7. **Is the evidence sufficient to justify prospective shadow testing?** No experiment shows a cost-robust, cohort-consistent positive expectancy with an adequate sample. If the team still wants one paper-only shadow probe, S2-B (failed-breakout reversal) has the clearest mechanistic rationale independent of its noisy simulation numbers - that is a hypothesis preference, not a statistical conclusion.

## 9. Overfitting & multiple-comparison caveats

- All thresholds fixed before evaluation; nothing tuned on validation or OOS.
- 11 primary variant rows + 3 secondary OR variants = 14 headline comparisons on the same ~70 days; some positive rows would appear by chance even with zero true edge.
- Breakout-triggered variants are correlated subsets of one underlying event set; figures must not be added or compared as if independent.
- n of roughly 10-20 OOS events per variant supports no significance claim; CIs shown for transparency.

## 10. Determinism

- The full pipeline ran twice in-process; the serialized results JSON is identical across runs (sha256 95b34871c3d7c293...).

## 11. Isolation & non-promotion

- No changes to the Asian-breakout study or any existing baseline.
- No strategy promoted to execution eligibility; no orders sent; runner not activated.