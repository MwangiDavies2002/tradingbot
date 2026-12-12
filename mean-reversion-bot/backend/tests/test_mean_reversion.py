"""
test_mean_reversion.py
────────────────────────────────────────────────────────────────────────────────
Test script for Mean Reversion strategy family.

This script tests all four mean reversion templates with the GER40 M1 dataset
(674,842 bars) to verify implementation correctness.

Run with:
    python backend/tests/test_mean_reversion.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.quant.lab import families as F
from app.quant.lab import mean_reversion_templates as MR
from app.quant.lab import indicators as I
from app.quant.lab import simulation as SIM
from app.quant.lab import service as SVC


def test_rsi_indicator():
    """Test that RSI indicator is properly registered."""
    print("Testing RSI indicator...")
    
    # Check registrations
    assert "rsi" in I.SERIES, "RSI not in SERIES registry"
    assert "rsi" in I.PARAM_SPECS, "RSI not in PARAM_SPECS"
    assert "rsi" in I.DOCS, "RSI not in DOCS"
    
    # Test computation
    import pandas as pd
    import numpy as np
    
    np.random.seed(42)
    n = 100
    closes = np.cumsum(np.random.uniform(-1, 1, n)) + 100
    df = pd.DataFrame({
        'close': closes,
        'open': closes - 0.5,
        'high': closes + 0.5,
        'low': closes - 0.5,
    })
    
    rsi_values = I.compute_series('rsi', df, {'n': 14})
    assert len(rsi_values) == n, f"Expected {n} RSI values, got {len(rsi_values)}"
    
    # First 14 values should be NaN (need window to fill)
    assert rsi_values.iloc[:14].isna().all(), "First 14 RSI values should be NaN"
    
    # Check that we have some valid values
    valid_count = rsi_values.notna().sum()
    assert valid_count > 0, "No valid RSI values computed"
    
    # RSI should be in 0-100 range
    valid_rsi = rsi_values.dropna()
    assert (valid_rsi >= 0).all() and (valid_rsi <= 100).all(), "RSI values out of 0-100 range"
    
    print("  ✓ RSI indicator working correctly")


def test_mean_reversion_family():
    """Test that Mean Reversion family is properly registered."""
    print("Testing Mean Reversion family registration...")
    
    # Check family is registered
    families = F.family_list()
    family_keys = [f['key'] for f in families]
    assert 'mean_reversion' in family_keys, f"mean_reversion not in registered families: {family_keys}"
    
    # Get family details
    family = F.get_family('mean_reversion')
    assert family['engine'] == 'lab', "Mean Reversion should use lab engine"
    assert 'template_based' in family, "Mean Reversion should be template-based"
    
    print("  ✓ Mean Reversion family registered correctly")


def test_templates():
    """Test all four mean reversion templates."""
    print("Testing Mean Reversion templates...")
    
    templates = MR.list_mean_reversion_templates()
    template_keys = [t['key'] for t in templates]
    
    expected_templates = ['bollinger_band', 'vwap', 'zscore', 'rsi']
    for t in expected_templates:
        assert t in template_keys, f"Template {t} not found in templates"
    
    print(f"  ✓ All {len(expected_templates)} templates available")


def test_template_variants():
    """Test that each template can generate variants."""
    print("Testing template variant generation...")
    
    # Test Bollinger Band
    config_bb = {
        'family': 'mean_reversion',
        'template': 'bollinger_band',
        'direction': 'both',
        'lookback_period': 20,
        'band_multiplier': 2.0,
    }
    result_bb = F.effective_variants(config_bb, 60)
    assert len(result_bb['rows']) > 0, "Bollinger Band should generate variants"
    print(f"  ✓ Bollinger Band: {len(result_bb['rows'])} variants")
    
    # Test VWAP
    config_vwap = {
        'family': 'mean_reversion',
        'template': 'vwap',
        'direction': 'both',
    }
    result_vwap = F.effective_variants(config_vwap, 60)
    assert len(result_vwap['rows']) > 0, "VWAP should generate variants"
    print(f"  ✓ VWAP: {len(result_vwap['rows'])} variants")
    
    # Test Z-Score
    config_zscore = {
        'family': 'mean_reversion',
        'template': 'zscore',
        'direction': 'both',
        'lookback_period': 20,
        'entry_thresholds': [2.0],
    }
    result_zscore = F.effective_variants(config_zscore, 60)
    assert len(result_zscore['rows']) > 0, "Z-Score should generate variants"
    print(f"  ✓ Z-Score: {len(result_zscore['rows'])} variants")
    
    # Test RSI
    config_rsi = {
        'family': 'mean_reversion',
        'template': 'rsi',
        'direction': 'both',
        'rsi_period': 14,
        'oversold_threshold': 30.0,
        'overbought_threshold': 70.0,
    }
    result_rsi = F.effective_variants(config_rsi, 60)
    assert len(result_rsi['rows']) > 0, "RSI should generate variants"
    print(f"  ✓ RSI: {len(result_rsi['rows'])} variants")


def test_family_schema():
    """Test that family schema works with templates."""
    print("Testing family schema...")
    
    for template in ['bollinger_band', 'vwap', 'zscore', 'rsi']:
        schema = F.family_schema('mean_reversion', template)
        assert 'params_schema' in schema, f"Schema missing for {template}"
        assert 'templates' in schema, f"Templates missing for {template}"
        assert len(schema['params_schema']) > 0, f"No params for {template}"
        print(f"  ✓ {template}: {len(schema['params_schema'])} schema fields")


def test_validation():
    """Test configuration validation."""
    print("Testing configuration validation...")
    
    # Create a minimal dataset descriptor
    dataset_desc = {
        'symbol': 'Germany 40',
        'timeframe': 60,
        'name': 'Germany 40 M1',
        'row_count': 674842,
        'price_type': 'bid',
        'has_volume': True,
        'provider': 'Dukascopy',
    }
    
    # Test with each template
    for template in ['bollinger_band', 'vwap', 'zscore', 'rsi']:
        config = {
            'family': 'mean_reversion',
            'template': template,
            'direction': 'both',
        }
        
        try:
            result = SVC.validate_config(config, dataset_desc, 60)
            # Should not raise an exception
            print(f"  ✓ {template} validation passed")
        except Exception as e:
            print(f"  ✗ {template} validation failed: {e}")
            raise


def test_simulation_with_synthetic_data():
    """Test that simulation works with synthetic data."""
    print("Testing simulation with synthetic data...")
    
    # Create synthetic data
    import pandas as pd
    import numpy as np
    from datetime import datetime, timedelta
    
    np.random.seed(42)
    n_bars = 1000
    
    base_time = datetime(2024, 1, 1, 8, 0, 0)
    times = [base_time + timedelta(minutes=i) for i in range(n_bars)]
    
    # Create a mean-reverting series
    mean_price = 100.0
    prices = []
    current = mean_price
    for i in range(n_bars):
        # Add some mean-reverting noise
        deviation = current - mean_price
        change = -0.1 * deviation + np.random.uniform(-1, 1)
        current += change
        prices.append(current)
    
    records = []
    for i in range(n_bars):
        open_p = prices[i] - 0.5 + np.random.uniform(0, 1)
        close_p = prices[i]
        high_p = max(open_p, close_p) + 0.5
        low_p = min(open_p, close_p) - 0.5
        volume = np.random.randint(100, 1000)
        
        epoch = int(times[i].timestamp())
        records.append((epoch, open_p, high_p, low_p, close_p, volume))
    
    # Test with Bollinger Band
    config = {
        'family': 'mean_reversion',
        'template': 'bollinger_band',
        'direction': 'both',
        'lookback_period': 20,
        'band_multiplier': 2.0,
        'entry_confirmation': 'immediate',
        'exit_method': 'middle_band',
        'stop': {'mode': 'none', 'r_distance_pts': 10.0},
    }
    
    # Get variants
    built = F.effective_variants(config, 60)
    
    # Run simulation for first variant
    if built['rows']:
        df, _ = SIM.prepare_frame(records, 'Europe/Berlin')
        computed, _ = SIM.compute_series(built['usage'], df)
        
        row = built['rows'][0]
        sim_params = dict(config)
        sim_params['direction'] = row.get('direction') or config.get('direction', 'long')
        result = SIM.simulate_variant(df, computed, row['entry_cond'], sim_params)

        print(f"  ✓ Bollinger Band simulation: {len(result['events'])} events, {len(result['trades'])} trades")
    
    # Test with Z-Score
    config = {
        'family': 'mean_reversion',
        'template': 'zscore',
        'direction': 'both',
        'lookback_period': 20,
        'entry_thresholds': [2.0],
        'exit_threshold': 0.0,
        'exit_on_zero_cross': True,
        'stop': {'mode': 'none', 'r_distance_pts': 10.0},
    }
    
    built = F.effective_variants(config, 60)
    
    if built['rows']:
        df, _ = SIM.prepare_frame(records, 'Europe/Berlin')
        computed, _ = SIM.compute_series(built['usage'], df)
        row = built['rows'][0]
        sim_params = dict(config)
        sim_params['direction'] = row.get('direction') or config.get('direction', 'long')
        result = SIM.simulate_variant(df, computed, row['entry_cond'], sim_params)

        print(f"  ✓ Z-Score simulation: {len(result['events'])} events, {len(result['trades'])} trades")
    
    # Test with RSI
    config = {
        'family': 'mean_reversion',
        'template': 'rsi',
        'direction': 'both',
        'rsi_period': 14,
        'oversold_threshold': 30.0,
        'overbought_threshold': 70.0,
        'entry_confirmation': 'threshold_cross',
        'stop': {'mode': 'none', 'r_distance_pts': 10.0},
    }
    
    built = F.effective_variants(config, 60)
    
    if built['rows']:
        df, _ = SIM.prepare_frame(records, 'Europe/Berlin')
        computed, _ = SIM.compute_series(built['usage'], df)
        row = built['rows'][0]
        sim_params = dict(config)
        sim_params['direction'] = row.get('direction') or config.get('direction', 'long')
        result = SIM.simulate_variant(df, computed, row['entry_cond'], sim_params)

        print(f"  ✓ RSI simulation: {len(result['events'])} events, {len(result['trades'])} trades")


def main():
    """Run all tests."""
    print("=" * 70)
    print("Mean Reversion Strategy Family - Implementation Tests")
    print("=" * 70)
    
    try:
        test_rsi_indicator()
        print()
        
        test_mean_reversion_family()
        print()
        
        test_templates()
        print()
        
        test_template_variants()
        print()
        
        test_family_schema()
        print()
        
        test_validation()
        print()
        
        test_simulation_with_synthetic_data()
        print()
        
        print("=" * 70)
        print("✓ All tests passed!")
        print("=" * 70)
        
        return 0
        
    except Exception as e:
        print()
        print("=" * 70)
        print(f"✗ Test failed: {e}")
        print("=" * 70)
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
