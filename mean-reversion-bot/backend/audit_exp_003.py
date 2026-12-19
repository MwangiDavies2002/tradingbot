import sqlite3
import json
import pandas as pd
import numpy as np
from scipy import stats

def audit_experiment_003():
    conn = sqlite3.connect('data/local.db')
    cursor = conn.cursor()
    
    # 1. Get the latest run ID for Experiment 003
    cursor.execute("SELECT id FROM macro_research_runs WHERE title LIKE '%Experiment 003%' ORDER BY id DESC LIMIT 1")
    row = cursor.fetchone()
    if not row:
        print("Experiment 003 not found.")
        return
    
    run_id = row[0]
    
    # Get results from macro_research_results
    cursor.execute("SELECT results_json FROM macro_research_results WHERE run_id = ?", (run_id,))
    res_row = cursor.fetchone()
    results = json.loads(res_row[0]) if res_row else {}
    
    print(f"Audit of Run ID: {run_id}")
    
    # 2. Extract event-level observations
    cursor.execute("""
        SELECT release_date, actual, forecast, return_1h, surprise, standardized_surprise 
        FROM macro_research_observations 
        WHERE run_id = ? AND is_excluded = 0
    """, (run_id,))
    
    obs = cursor.fetchall()
    df = pd.DataFrame(obs, columns=['date', 'actual', 'forecast', 'ret_1h', 'surprise', 'std_surprise'])
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date')
    
    # 3. Re-calculate predictions based on surprise direction (as used in Experiment 003 logic)
    # The logic in run_experiment_003.py:
    # surprise > 0 -> expect ret < 0 (inverse relationship found in Exp 002)
    # surprise < 0 -> expect ret > 0
    
    df['pred_dir'] = np.where(df['surprise'] > 0, -1, 1)
    df['actual_dir'] = np.where(df['ret_1h'] > 0, 1, -1)
    df['correct'] = (df['pred_dir'] == df['actual_dir']).astype(int)
    
    # 4. Period splits
    dev = df[df['date'] < '2021-01-01']
    val = df[(df['date'] >= '2021-01-01') & (df['date'] < '2023-01-01')]
    test = df[df['date'] >= '2023-01-01']
    
    def calc_stats(subset, name):
        count = len(subset)
        if count == 0: return
        correct = subset['correct'].sum()
        acc = correct / count
        # Confidence Interval (95%)
        z = 1.96
        ci = z * np.sqrt((acc * (1 - acc)) / count)
        
        # Baseline 1: Always Buy (Gold rises)
        buy_acc = (subset['actual_dir'] == 1).mean()
        # Baseline 2: Always Sell
        sell_acc = (subset['actual_dir'] == -1).mean()
        
        print(f"\n--- {name} Period ---")
        print(f"Total Events: {count}")
        print(f"Correct: {correct}")
        print(f"Accuracy: {acc:.1%} (CI: +/- {ci:.1%})")
        print(f"Baseline (Always Buy): {buy_acc:.1%}")
        print(f"Baseline (Always Sell): {sell_acc:.1%}")
        print(f"Edge vs Best Baseline: {acc - max(buy_acc, sell_acc):+.1%}")

    calc_stats(dev, "Development")
    calc_stats(val, "Validation")
    calc_stats(test, "Untouched Test")
    
    conn.close()

if __name__ == "__main__":
    audit_experiment_003()
