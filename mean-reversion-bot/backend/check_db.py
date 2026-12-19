import sqlite3
import os

db_path = r"C:\Users\win\Desktop\mean-reversion-bot_2\mean-reversion-bot\backend\data\local.db"
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

print("Timeframes available:")
cursor.execute("SELECT DISTINCT timeframe FROM candles")
print(cursor.fetchall())

print("\nSample candles for XAUUSD:")
cursor.execute("SELECT ts, open, high, low, close, timeframe FROM candles WHERE symbol='XAUUSD' LIMIT 5")
print(cursor.fetchall())

print("\nSample CPI observations:")
cursor.execute("SELECT release_date, actual, forecast, surprise FROM macro_observations WHERE event_id=1 LIMIT 5")
print(cursor.fetchall())

conn.close()
