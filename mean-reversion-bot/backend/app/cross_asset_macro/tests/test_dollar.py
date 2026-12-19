import pytest
from app.cross_asset_macro.analytics.dollar_calculator import DollarCalculator

def test_gold_dollar_calculation():
    # Long 0.1 lots XAUUSD, $10 move ($2000 -> $2010)
    # Spec: 100 contract size, 0.01 pip
    # Gross: 10 * 100 * 0.1 = $100
    res = DollarCalculator.calculate_trade_outcome(
        symbol="XAUUSD",
        entry_price=2000.0,
        exit_price=2010.0,
        direction="long",
        lots=0.1,
        account_balance=1000.0,
        spread_pips=0.0, # zero to check gross
        commission_per_lot=0.0,
        slippage_pips=0.0
    )
    assert res["gross_profit"] == 100.0
    assert res["net_profit"] == 100.0
    assert res["account_impact"]["return_pct"] == 10.0

def test_forex_dollar_calculation():
    # Long 1.0 lot EURUSD, 100 pip move (1.1000 -> 1.1100)
    # Spec: 100,000 contract size
    # Gross: 0.0100 * 100,000 * 1.0 = $1,000
    res = DollarCalculator.calculate_trade_outcome(
        symbol="EURUSD",
        entry_price=1.1000,
        exit_price=1.1100,
        direction="long",
        lots=1.0,
        account_balance=10000.0,
        spread_pips=2.0, # 2 pips = 0.0002 * 100,000 * 1.0 = $20
        commission_per_lot=5.0, # $5
        slippage_pips=0.0
    )
    assert res["gross_profit"] == 1000.0
    assert res["costs"]["spread"] == 20.0
    assert res["costs"]["commission"] == 5.0
    assert res["net_profit"] == 975.0

def test_position_sizing():
    # $10,000 balance, 1% risk ($100), 50 pip stop EURUSD
    # Pip value = 0.0001 * 100,000 = $10
    # Lots = 100 / (50 * 10) = 0.2
    lots = DollarCalculator.calculate_position_size(
        symbol="EURUSD",
        account_balance=10000.0,
        risk_pct=1.0,
        stop_loss_pips=50.0
    )
    assert lots == 0.2
