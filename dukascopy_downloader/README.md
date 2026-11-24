# Dukascopy M1 Downloader

Downloads ~5 years (1826 days) of tick data from the Dukascopy data feed for
EURUSD, GBPUSD and XAUUSD, then resamples it into one-minute BID OHLC CSVs.

## Usage

```bash
pip install -r requirements.txt
python download_dukascopy_m1.py
```

## Output

CSV files are saved to `~/Downloads/TradingData/`:

- `eurusd_m1_<START>_<END>.csv`
- `gbpusd_m1_<START>_<END>.csv`
- `xauusd_m1_<START>_<END>.csv`

Columns: `timestamp, open, high, low, close, tick_volume` (bid side, UTC).

## Notes

- One hour of ticks is fetched per request (`XXh_ticks.bi5`, LZMA-compressed,
  20-byte big-endian tick records).
- A 0.05 s pause between requests throttles the download; a full 5-year run
  for 3 symbols takes a long time (43,800+ requests per symbol) and may take
  several hours. Interruptions restart from the beginning — reduce
  `START`/`END` in the script to resume in chunks.
