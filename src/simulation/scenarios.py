"""
Scenario analysis and simulation engine.
"""
from decimal import Decimal
from typing import List, Dict
import logging
import uuid

from ..utils.models import ArbitrageOpportunity, SimulationResult
from ..utils.helpers import calculate_spread_payoff, calculate_polymarket_payoff
from .slippage import PolymarketSlippageModel, OptionsSlippageModel
from .costs import CostCalculator, PositionSizer

logger = logging.getLogger("ArbLogic.Scenarios")


class ScenarioSimulator:
    """Simulate arbitrage execution under various scenarios"""
    
    def __init__(
        self,
        capital: Decimal = Decimal("10000")
    ):
        """
        Initialize simulator.
        
        Args:
            capital: Available capital
        """
        self.pm_slippage = PolymarketSlippageModel()
        self.opt_slippage = OptionsSlippageModel()
        self.cost_calc = CostCalculator()
        self.position_sizer = PositionSizer(max_capital=capital)
    
    def simulate_opportunity(
        self,
        opportunity: ArbitrageOpportunity,
        scenarios: List[Dict[str, Decimal]] = None
    ) -> SimulationResult:
        """
        Simulate execution of an arbitrage opportunity.
        
        Args:
            opportunity: Detected arbitrage opportunity
            scenarios: List of price scenarios to test
                      Each scenario: {"price": Decimal, "probability": Decimal}
                      
        Returns:
            SimulationResult with P&L projections
        """
        pm_contract = opportunity.polymarket_contract
        spread = opportunity.options_spread
        
        # Default scenarios if not provided
        if scenarios is None:
            scenarios = self._generate_default_scenarios(
                threshold=pm_contract.threshold,
                spread=spread
            )
        
        # Calculate position size
        sizing = self.position_sizer.calculate_position_size(
            expected_profit_per_unit=opportunity.expected_profit,
            capital_required_per_unit=pm_contract.yes_price + spread.net_cost,
            pm_liquidity=pm_contract.yes_liquidity,
            options_volume=spread.long_leg.volume + spread.short_leg.volume,
            max_loss_per_unit=pm_contract.yes_price + spread.net_cost
        )
        
        position_size = sizing["recommended_size"]
        
        if position_size == 0:
            logger.warning(f"Position size is 0: {sizing.get('reason', 'Unknown')}")
            return SimulationResult(
                opportunity_id=opportunity.id,
                scenarios={},
                expected_pnl=Decimal(0),
                worst_case_pnl=Decimal(0),
                best_case_pnl=Decimal(0),
                expected_slippage_polymarket=Decimal(0),
                expected_slippage_options=Decimal(0),
                total_costs=Decimal(0),
                recommended_size=0
            )
        
        # Calculate execution costs with slippage
        pm_effective_price, pm_total_cost = self.pm_slippage.calculate_slippage(
            order_size=Decimal(str(position_size)),
            current_price=pm_contract.yes_price,
            available_liquidity=pm_contract.yes_liquidity,
            side="buy"
        )
        
        opt_net_debit, opt_total_cost = self.opt_slippage.calculate_spread_slippage(
            contracts=position_size,
            long_leg_bid=spread.long_leg.bid,
            long_leg_ask=spread.long_leg.ask,
            short_leg_bid=spread.short_leg.bid,
            short_leg_ask=spread.short_leg.ask,
            long_leg_volume=spread.long_leg.volume,
            short_leg_volume=spread.short_leg.volume
        )
        
        # Calculate costs
        costs = self.cost_calc.calculate_total_execution_cost(
            pm_position_size=Decimal(str(position_size)),
            pm_fill_price=pm_effective_price,
            options_contracts=position_size,
            long_fill_price=spread.long_leg.ask,  # Conservative
            short_fill_price=spread.short_leg.bid
        )
        
        # Simulate each scenario
        scenario_results = {}
        pnls = []
        
        for scenario in scenarios:
            final_price = scenario["price"]
            probability = scenario.get("probability", Decimal("1.0") / len(scenarios))
            
            # Polymarket payoff
            pm_payoff = calculate_polymarket_payoff(
                spot_price=final_price,
                threshold=pm_contract.threshold,
                condition=pm_contract.condition,
                position="yes",
                entry_price=pm_effective_price
            ) * position_size
            
            # Options spread payoff
            spread_payoff = calculate_spread_payoff(
                spot_price=final_price,
                long_strike=spread.long_leg.strike,
                short_strike=spread.short_leg.strike,
                spread_type=spread.spread_type,
                net_cost=opt_net_debit
            ) * position_size * 100  # Per contract = 100 shares
            
            # Net P&L
            net_pnl = pm_payoff + spread_payoff - costs["total_fees"]
            
            scenario_results[f"price_{final_price}"] = {
                "final_price": float(final_price),
                "probability": float(probability),
                "pm_payoff": float(pm_payoff),
                "spread_payoff": float(spread_payoff),
                "net_pnl": float(net_pnl)
            }
            
            pnls.append((net_pnl, probability))
        
        # Calculate expected P&L
        expected_pnl = sum(pnl * prob for pnl, prob in pnls)
        worst_case_pnl = min(pnl for pnl, _ in pnls)
        best_case_pnl = max(pnl for pnl, _ in pnls)
        
        # Slippage amounts
        pm_slippage = (pm_effective_price - pm_contract.yes_price) * position_size
        opt_slippage = (opt_net_debit - spread.net_cost) * position_size * 100
        
        result = SimulationResult(
            opportunity_id=opportunity.id,
            scenarios=scenario_results,
            expected_pnl=expected_pnl,
            worst_case_pnl=worst_case_pnl,
            best_case_pnl=best_case_pnl,
            expected_slippage_polymarket=pm_slippage,
            expected_slippage_options=opt_slippage,
            total_costs=costs["total_fees"],
            recommended_size=position_size
        )
        
        logger.info(
            f"Simulation complete: size={position_size}, "
            f"expected_pnl=${expected_pnl:.2f}, "
            f"worst=${worst_case_pnl:.2f}, best=${best_case_pnl:.2f}"
        )
        
        return result
    
    def _generate_default_scenarios(
        self,
        threshold: Decimal,
        spread
    ) -> List[Dict[str, Decimal]]:
        """
        Generate default price scenarios for simulation.
        
        Returns scenarios around the threshold and spread strikes.
        """
        scenarios = []
        
        # Way below threshold
        scenarios.append({
            "price": threshold * Decimal("0.90"),
            "probability": Decimal("0.15")
        })
        
        # Slightly below threshold
        scenarios.append({
            "price": threshold * Decimal("0.98"),
            "probability": Decimal("0.15")
        })
        
        # At threshold
        scenarios.append({
            "price": threshold,
            "probability": Decimal("0.20")
        })
        
        # Between strikes
        mid_strikes = (spread.long_leg.strike + spread.short_leg.strike) / 2
        scenarios.append({
            "price": mid_strikes,
            "probability": Decimal("0.30")
        })
        
        # Above short strike
        scenarios.append({
            "price": spread.short_leg.strike * Decimal("1.02"),
            "probability": Decimal("0.20")
        })
        
        return scenarios
    
    def batch_simulate(
        self,
        opportunities: List[ArbitrageOpportunity]
    ) -> List[SimulationResult]:
        """
        Simulate multiple opportunities and rank them.
        
        Returns:
            Sorted list of simulation results by expected P&L
        """
        results = []
        
        for opp in opportunities:
            try:
                result = self.simulate_opportunity(opp)
                results.append(result)
            except Exception as e:
                logger.error(f"Failed to simulate opportunity {opp.id}: {e}")
        
        # Sort by expected P&L
        results.sort(key=lambda r: r.expected_pnl, reverse=True)
        
        logger.info(f"Simulated {len(results)} opportunities")
        return results
