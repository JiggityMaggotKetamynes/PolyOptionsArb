"""
Cost calculation for arbitrage execution.
"""
from decimal import Decimal
from typing import Dict
import logging

logger = logging.getLogger("ArbLogic.Costs")


class CostCalculator:
    """Calculate total costs for arbitrage execution"""
    
    def __init__(
        self,
        polymarket_fee_rate: Decimal = Decimal("0.02"),  # 2%
        polymarket_gas_fee: Decimal = Decimal("5.00"),  # Average gas in USD
        options_commission_per_contract: Decimal = Decimal("0.65"),
        options_min_commission: Decimal = Decimal("1.00"),
        options_regulatory_fee_rate: Decimal = Decimal("0.0000278")  # SEC/FINRA fees
    ):
        """
        Initialize cost calculator.
        
        Args:
            polymarket_fee_rate: Trading fee rate
            polymarket_gas_fee: Gas fee for on-chain transactions
            options_commission_per_contract: Per-contract commission
            options_min_commission: Minimum commission per order
            options_regulatory_fee_rate: Regulatory fees
        """
        self.pm_fee_rate = polymarket_fee_rate
        self.pm_gas_fee = polymarket_gas_fee
        self.opt_commission = options_commission_per_contract
        self.opt_min_commission = options_min_commission
        self.opt_reg_fee_rate = options_regulatory_fee_rate
    
    def calculate_polymarket_costs(
        self,
        position_size: Decimal,
        fill_price: Decimal
    ) -> Dict[str, Decimal]:
        """
        Calculate Polymarket execution costs.
        
        Args:
            position_size: Number of contracts
            fill_price: Average fill price (0-1)
            
        Returns:
            Dictionary with cost breakdown
        """
        notional = position_size * fill_price
        trading_fee = notional * self.pm_fee_rate
        gas_fee = self.pm_gas_fee
        
        total = trading_fee + gas_fee
        
        return {
            "notional": notional,
            "trading_fee": trading_fee,
            "gas_fee": gas_fee,
            "total": total,
            "effective_price": fill_price + (total / position_size if position_size > 0 else Decimal(0))
        }
    
    def calculate_options_costs(
        self,
        contracts: int,
        long_fill_price: Decimal,
        short_fill_price: Decimal
    ) -> Dict[str, Decimal]:
        """
        Calculate options spread execution costs.
        
        Args:
            contracts: Number of spread contracts
            long_fill_price: Fill price for long leg
            short_fill_price: Fill price for short leg
            
        Returns:
            Dictionary with cost breakdown
        """
        # Commission (2 legs)
        commission = max(
            self.opt_min_commission * 2,
            contracts * self.opt_commission * 2
        )
        
        # Notional values (each contract = 100 shares)
        long_notional = long_fill_price * 100 * contracts
        short_notional = short_fill_price * 100 * contracts
        net_notional = long_notional - short_notional
        
        # Regulatory fees (on sale proceeds)
        regulatory_fee = short_notional * self.opt_reg_fee_rate
        
        # Total cost
        total = commission + regulatory_fee
        
        # Net debit per spread
        net_debit = long_fill_price - short_fill_price
        effective_debit = net_debit + (total / (contracts * 100) if contracts > 0 else Decimal(0))
        
        return {
            "long_notional": long_notional,
            "short_notional": short_notional,
            "net_notional": net_notional,
            "commission": commission,
            "regulatory_fees": regulatory_fee,
            "total": total,
            "net_debit": net_debit,
            "effective_debit": effective_debit
        }
    
    def calculate_total_execution_cost(
        self,
        pm_position_size: Decimal,
        pm_fill_price: Decimal,
        options_contracts: int,
        long_fill_price: Decimal,
        short_fill_price: Decimal
    ) -> Dict[str, Decimal]:
        """
        Calculate total cost for full arbitrage execution.
        
        Returns:
            Complete cost breakdown
        """
        pm_costs = self.calculate_polymarket_costs(pm_position_size, pm_fill_price)
        opt_costs = self.calculate_options_costs(
            options_contracts,
            long_fill_price,
            short_fill_price
        )
        
        total_capital = pm_costs["notional"] + opt_costs["net_notional"]
        total_fees = pm_costs["total"] + opt_costs["total"]
        
        return {
            "polymarket": pm_costs,
            "options": opt_costs,
            "total_capital_required": total_capital,
            "total_fees": total_fees,
            "total_cost": total_capital + total_fees,
            "fee_percentage": (total_fees / total_capital * 100) if total_capital > 0 else Decimal(0)
        }


class PositionSizer:
    """Determine optimal position size for opportunities"""
    
    def __init__(
        self,
        max_capital: Decimal = Decimal("10000"),
        max_position_pct: Decimal = Decimal("0.25"),  # Max 25% of capital per trade
        min_expected_profit_pct: Decimal = Decimal("0.05")  # Min 5% expected return
    ):
        """
        Initialize position sizer.
        
        Args:
            max_capital: Total available capital
            max_position_pct: Maximum % of capital per position
            min_expected_profit_pct: Minimum expected profit %
        """
        self.max_capital = max_capital
        self.max_position_pct = max_position_pct
        self.min_expected_profit_pct = min_expected_profit_pct
    
    def calculate_position_size(
        self,
        expected_profit_per_unit: Decimal,
        capital_required_per_unit: Decimal,
        pm_liquidity: Decimal,
        options_volume: int,
        max_loss_per_unit: Decimal
    ) -> Dict[str, any]:
        """
        Calculate optimal position size.
        
        Args:
            expected_profit_per_unit: Expected profit per unit of position
            capital_required_per_unit: Capital required per unit
            pm_liquidity: Available Polymarket liquidity
            options_volume: Options daily volume
            max_loss_per_unit: Maximum loss per unit
            
        Returns:
            Position sizing recommendation
        """
        # Check minimum profit requirement
        profit_pct = (expected_profit_per_unit / capital_required_per_unit) if capital_required_per_unit > 0 else Decimal(0)
        if profit_pct < self.min_expected_profit_pct:
            return {
                "recommended_size": 0,
                "reason": f"Expected profit {profit_pct*100:.2f}% below minimum {self.min_expected_profit_pct*100:.2f}%",
                "max_size": 0
            }
        
        # Capital constraint
        max_size_capital = (self.max_capital * self.max_position_pct) / capital_required_per_unit
        
        # Liquidity constraints
        max_size_pm_liquidity = pm_liquidity * Decimal("0.2")  # Use max 20% of liquidity
        max_size_options_liquidity = Decimal(str(options_volume * 0.1))  # Max 10% of volume
        
        # Risk constraint (Kelly criterion simplified)
        win_prob = Decimal("0.7")  # Assume 70% success rate (conservative)
        kelly_fraction = (win_prob * expected_profit_per_unit - (1 - win_prob) * max_loss_per_unit) / expected_profit_per_unit
        kelly_fraction = max(Decimal(0), min(kelly_fraction, Decimal("0.25")))  # Cap at 25%
        max_size_kelly = (self.max_capital * kelly_fraction) / capital_required_per_unit
        
        # Take minimum of all constraints
        recommended_size = min(
            max_size_capital,
            max_size_pm_liquidity,
            max_size_options_liquidity,
            max_size_kelly
        )
        
        # Round down to whole contracts for options
        recommended_size = int(recommended_size)
        
        return {
            "recommended_size": recommended_size,
            "expected_profit": recommended_size * expected_profit_per_unit,
            "capital_required": recommended_size * capital_required_per_unit,
            "constraints": {
                "capital": float(max_size_capital),
                "pm_liquidity": float(max_size_pm_liquidity),
                "options_liquidity": float(max_size_options_liquidity),
                "kelly": float(max_size_kelly)
            },
            "profit_pct": float(profit_pct * 100),
            "max_loss": recommended_size * max_loss_per_unit
        }
