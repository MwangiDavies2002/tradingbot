from typing import Dict, Any, List, Optional
import math

class DollarCalculator:
    """
    Calculates hypothetical dollar outcomes for trading research experiments.
    """
    
    # Contract specifications
    INSTRUMENT_SPECS = {
        "XAUUSD": {
            "contract_size": 100,  # 1 lot = 100 ounces
            "pip_size": 0.01,
            "pip_value": 1.0,     # per 1 lot, 0.01 move = $1.00
            "min_lot": 0.01,
            "currency": "USD"
        },
        "EURUSD": {
            "contract_size": 100000, # 1 lot = 100,000 units
            "pip_size": 0.0001,
            "pip_value": 10.0,
            "min_lot": 0.01,
            "currency": "USD"
        },
        "GBPUSD": {
            "contract_size": 100000,
            "pip_size": 0.0001,
            "pip_value": 10.0,
            "min_lot": 0.01,
            "currency": "USD"
        },
        "USDJPY": {
            "contract_size": 100000,
            "pip_size": 0.01,
            "pip_value": 1000.0, # (Approx in JPY, but usually normalized to account currency)
            "min_lot": 0.01,
            "currency": "JPY"
        }
    }

    @classmethod
    def calculate_trade_outcome(
        cls,
        symbol: str,
        entry_price: float,
        exit_price: float,
        direction: str,  # "long" or "short"
        lots: float,
        account_balance: float = 1000.0,
        spread_pips: float = 2.0,
        commission_per_lot: float = 5.0,
        slippage_pips: float = 0.5
    ) -> Dict[str, Any]:
        spec = cls.INSTRUMENT_SPECS.get(symbol)
        if not spec:
            # Fallback for unknown instruments - generic 100k contract
            spec = {
                "contract_size": 100000,
                "pip_size": 0.0001,
                "pip_value": 10.0,
                "min_lot": 0.01,
                "currency": "USD"
            }
            is_estimated = True
        else:
            is_estimated = False

        pip_size = spec["pip_size"]
        contract_size = spec["contract_size"]
        
        # Calculate price change
        price_diff = exit_price - entry_price if direction.lower() == "long" else entry_price - exit_price
        
        # Convert to pips
        pips_gained = price_diff / pip_size
        
        # Gross Profit (without costs)
        # For gold: (PriceDiff * 100) * lots
        # For forex: (PriceDiff * 100000) * lots
        gross_profit = price_diff * contract_size * lots
        
        # Costs
        spread_cost = spread_pips * pip_size * contract_size * lots
        commission_cost = commission_per_lot * lots
        slippage_cost = slippage_pips * pip_size * contract_size * lots
        
        total_costs = spread_cost + commission_cost + slippage_cost
        net_profit = gross_profit - total_costs
        
        return {
            "symbol": symbol,
            "direction": direction,
            "lots": lots,
            "price_move": price_diff,
            "pips": pips_gained,
            "gross_profit": round(gross_profit, 2),
            "net_profit": round(net_profit, 2),
            "costs": {
                "total": round(total_costs, 2),
                "spread": round(spread_cost, 2),
                "commission": round(commission_cost, 2),
                "slippage": round(slippage_cost, 2)
            },
            "account_impact": {
                "start_balance": account_balance,
                "end_balance": round(account_balance + net_profit, 2),
                "return_pct": round((net_profit / account_balance) * 100, 2)
            },
            "is_estimated": is_estimated,
            "contract_spec": spec
        }

    @classmethod
    def calculate_position_size(
        cls,
        symbol: str,
        account_balance: float,
        risk_pct: float,
        stop_loss_pips: float
    ) -> float:
        spec = cls.INSTRUMENT_SPECS.get(symbol, {"pip_size": 0.0001, "contract_size": 100000})
        risk_amount = account_balance * (risk_pct / 100)
        
        # Risk = Lots * StopLossPips * PipValue
        # PipValue = PipSize * ContractSize
        pip_value = spec["pip_size"] * spec["contract_size"]
        
        if stop_loss_pips <= 0:
            return 0.01
            
        lots = risk_amount / (stop_loss_pips * pip_value)
        return round(max(lots, spec.get("min_lot", 0.01)), 2)
