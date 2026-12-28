from decimal import Decimal

import pytest

from app.quant.lab.compound_account import (
    AccountScenario, BrokerSpec, FrozenTrade, TradeLeg, simulate_account,
)


SPEC = BrokerSpec(name="test")


def _trade(entry="2025-01-01 00:00:00+00:00", exit="2025-01-01 01:00:00+00:00",
           risk=500.0, gross=100.0, cost=10.0, legs=None, entry_px=2000.0,
           net=None):
    if legs is None:
        legs = (TradeLeg(exit, 1.0, gross, cost, gross - cost if net is None else net),)
    original_net = sum(leg.net_usd for leg in legs) if net is None else net
    return FrozenTrade(
        experiment="T", variant="V", label="test", entry_ts=entry, exit_ts=exit,
        entry_px=entry_px, side="short", stop_distance_price=risk / 100.0,
        risk_per_lot=risk, cohort="dev", legs=tuple(legs), original_net_per_lot=original_net,
        exit_reason="test", entry_date=entry[:10],
    )


def _run(trades, scenario=None, spec=SPEC, balance=50.0, months=None):
    return simulate_account(trades, spec, scenario or AccountScenario("percent", 0.01),
                            starting_balance=balance, months=months)


def test_percent_risk_below_minimum_is_untradeable():
    result = _run([_trade()], AccountScenario("percent", 0.01))
    row = result["rows"][0]
    assert row["untradeable"] is True
    assert row["skip_reason"] == "below_minimum_lot"
    assert result["summary"]["final_balance"] == 50.0
    assert result["summary"]["untradeable_signals"] == 1
    assert result["reconciliation"]["passed"] is True


def test_lot_rounding_floors_without_exceeding_risk():
    result = _run([_trade(risk=150.0, gross=0.0, cost=0.0)],
                  AccountScenario("percent", 0.02), balance=100.0)
    row = result["rows"][0]
    assert row["calculated_lot_size"] == pytest.approx(2.0 / 150.0)
    assert row["actual_executable_lot_size"] == pytest.approx(0.01)
    assert row["actual_risk_usd"] == pytest.approx(1.5)
    assert row["actual_risk_usd"] <= row["requested_risk_usd"]


def test_margin_capacity_caps_lots_and_margin_failure_halts():
    spec = BrokerSpec(name="margin", leverage=Decimal("100"))
    trade = _trade(risk=0.25, gross=0.0, cost=0.0, entry_px=2000.0)
    result = _run([trade], AccountScenario("percent", 0.05), spec=spec, balance=50.0)
    row = result["rows"][0]
    assert row["executable"] is True
    assert row["actual_executable_lot_size"] == pytest.approx(0.02)
    assert row["margin_required_usd"] == pytest.approx(40.0)

    failed = _run([trade], AccountScenario("percent", 0.05), spec=spec, balance=10.0)
    assert failed["rows"][0]["margin_failure"] is True
    assert failed["summary"]["account_status"] == "margin_failure"
    assert failed["summary"]["survived_complete_period"] is False


def test_depletion_caps_balance_and_skips_later_trades():
    trades = [
        _trade(entry="2025-01-01 00:00:00+00:00", exit="2025-01-01 01:00:00+00:00",
               risk=100.0, gross=-3000.0, cost=0.0),
        _trade(entry="2025-01-02 00:00:00+00:00", exit="2025-01-02 01:00:00+00:00",
               risk=100.0, gross=100.0, cost=0.0),
    ]
    result = _run(trades, AccountScenario("percent", 0.05))
    assert result["summary"]["final_balance"] == 0.0
    assert result["summary"]["blow_ups"] == 1
    assert result["summary"]["survived_complete_period"] is False
    assert result["rows"][0]["uncapped_ending_balance"] == pytest.approx(-10.0)
    assert result["rows"][1]["skipped_after_halt"] is True
    assert result["reconciliation"]["passed"] is True


def test_exact_zero_balance_is_depletion_and_halts_later_trades():
    trades = [
        _trade(entry="2025-01-01 00:00:00+00:00", exit="2025-01-01 01:00:00+00:00",
               risk=100.0, gross=-2500.0, cost=0.0),
        _trade(entry="2025-01-02 00:00:00+00:00", exit="2025-01-02 01:00:00+00:00",
               risk=100.0, gross=100.0, cost=0.0),
    ]
    result = _run(trades, AccountScenario("percent", 0.05))
    assert result["rows"][0]["uncapped_ending_balance"] == 0.0
    assert result["rows"][0]["blow_up"] is True
    assert result["summary"]["account_status"] == "depleted"
    assert result["summary"]["blow_ups"] == 1
    assert result["rows"][1]["skipped_after_halt"] is True
    assert result["reconciliation"]["passed"] is True


def test_halted_partial_trade_reconciles_executed_and_residual_volume():
    legs = (
        TradeLeg("2025-01-01 02:00:00+00:00", 0.5, -5000.0, 0.0, -5000.0),
        TradeLeg("2025-01-01 03:00:00+00:00", 0.5, 1000.0, 0.0, 1000.0),
    )
    trades = [
        _trade(risk=100.0, legs=legs),
        _trade(entry="2025-01-02 00:00:00+00:00", exit="2025-01-02 01:00:00+00:00",
               risk=100.0, gross=100.0, cost=0.0),
    ]
    result = _run(trades, AccountScenario("percent", 0.05))
    row = result["rows"][0]
    assert row["trade_completed"] is False
    assert row["halted_leg_volume_residual"] == pytest.approx(0.01)
    assert len(result["leg_rows"]) == 1
    assert result["rows"][1]["skipped_after_halt"] is True
    assert result["reconciliation"]["leg_volume_reconciled"] is True
    assert result["reconciliation"]["leg_pnl_reconciled"] is True
    assert result["reconciliation"]["passed"] is True


def test_cost_multiplier_scales_cost_not_net_pnl():
    result = _run([_trade(risk=5.0, gross=100.0, cost=10.0)],
                  AccountScenario("percent", 0.01, cost_multiplier=2.0), balance=500.0)
    row = result["rows"][0]
    assert row["transaction_costs"] == pytest.approx(20.0)
    assert row["net_profit_or_loss"] == pytest.approx(80.0)
    assert row["ending_balance"] == pytest.approx(580.0)


def test_partial_leg_residual_is_carried_to_final_leg():
    legs = (
        TradeLeg("2025-01-01 02:00:00+00:00", 0.25, 500.0, 9.75, 490.25),
        TradeLeg("2025-01-01 03:00:00+00:00", 0.75, -149.217525, 29.25, -178.467525),
    )
    result = _run([_trade(risk=250.0, legs=legs)], AccountScenario("percent", 0.01), balance=1000.0)
    row = result["rows"][0]
    assert row["executable"] is True
    assert row["actual_executable_lot_size"] == pytest.approx(0.04)
    assert len(result["leg_rows"]) == 2
    assert result["leg_rows"][0]["leg_actual_lots"] == pytest.approx(0.01)
    assert result["leg_rows"][1]["leg_actual_lots"] == pytest.approx(0.03)
    assert row["gross_profit_or_loss"] == pytest.approx(350.782475 * 0.04)
    assert row["transaction_costs"] == pytest.approx(39.0 * 0.04)
    assert result["reconciliation"]["leg_volume_reconciled"] is True
    assert result["reconciliation"]["leg_pnl_reconciled"] is True


def test_partial_target_below_minimum_is_not_assumed_executable():
    legs = (
        TradeLeg("2025-01-01 02:00:00+00:00", 0.25, 500.0, 9.75, 490.25),
        TradeLeg("2025-01-01 03:00:00+00:00", 0.75, -149.217525, 29.25, -178.467525),
    )
    result = _run([_trade(risk=100.0, legs=legs)], AccountScenario("percent", 0.05))
    assert result["rows"][0]["untradeable"] is True
    assert result["rows"][0]["skip_reason"] == "partial_target_below_minimum_lot"
    assert result["summary"]["final_balance"] == 50.0


def test_fixed_risk_above_equity_caps_depletion_and_never_compounds_negative():
    trades = [
        _trade(entry="2025-01-01 00:00:00+00:00", exit="2025-01-01 01:00:00+00:00",
               risk=100.0, gross=-100.0, cost=0.0),
        _trade(entry="2025-01-02 00:00:00+00:00", exit="2025-01-02 01:00:00+00:00",
               risk=100.0, gross=100.0, cost=0.0),
    ]
    result = _run(trades, AccountScenario("fixed", 100.0))
    assert result["rows"][0]["risk_exceeds_equity"] is True
    assert result["rows"][0]["ending_balance"] == 0.0
    assert result["rows"][0]["account_net_profit_or_loss"] == pytest.approx(-50.0)
    assert result["rows"][1]["skipped_after_halt"] is True
    assert result["summary"]["final_balance"] == 0.0


def test_monthly_balances_carry_flat_months_and_drawdown():
    trades = [
        _trade(entry="2025-01-01 00:00:00+00:00", exit="2025-01-01 01:00:00+00:00",
               risk=100.0, gross=1000.0, cost=0.0),
        _trade(entry="2025-02-01 00:00:00+00:00", exit="2025-02-01 01:00:00+00:00",
               risk=100.0, gross=-2000.0, cost=0.0),
    ]
    result = _run(trades, AccountScenario("percent", 0.01), balance=100.0,
                  months=["2025-01", "2025-02", "2025-03"])
    assert [row["ending_balance"] for row in result["monthly"]] == [110.0, 90.0, 90.0]
    assert result["summary"]["max_drawdown_usd"] == pytest.approx(20.0)
    assert result["summary"]["lowest_balance"] == pytest.approx(90.0)
    assert result["summary"]["highest_balance"] == pytest.approx(110.0)


def test_winner_removal_removes_only_highest_original_winner():
    trades = [
        _trade(entry=f"2025-01-0{index} 00:00:00+00:00",
               exit=f"2025-01-0{index} 01:00:00+00:00",
               risk=100.0, gross=gross, cost=0.0)
        for index, gross in enumerate((100.0, 200.0, 300.0), start=1)
    ]
    result = _run(trades, AccountScenario("percent", 0.01, winner_removal=1), balance=1000.0)
    assert [row["removed_winner"] for row in result["rows"]] == [False, False, True]
    assert result["summary"]["removed_winners"] == 1
    assert result["summary"]["losing_trades"] == 0
