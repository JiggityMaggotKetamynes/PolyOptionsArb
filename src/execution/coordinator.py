"""
Coordinator for executing complete arbitrage strategies across both markets.
"""
import asyncio
from typing import Optional
from decimal import Decimal
from datetime import datetime
import logging

from ..utils.models import ArbitrageOpportunity, ExecutionResult, SimulationResult
from .polymarket_exec import PolymarketExecutor
from .alpaca_exec import AlpacaExecutor

logger = logging.getLogger("ArbLogic.Coordinator")


class ExecutionCoordinator:
    """Coordinate execution across Polymarket and Alpaca"""
    
    def __init__(
        self,
        pm_executor: PolymarketExecutor,
        alpaca_executor: AlpacaExecutor,
        dry_run: bool = True
    ):
        """
        Initialize coordinator.
        
        Args:
            pm_executor: Polymarket executor instance
            alpaca_executor: Alpaca executor instance
            dry_run: If True, simulate execution without placing real orders
        """
        self.pm_executor = pm_executor
        self.alpaca_executor = alpaca_executor
        self.dry_run = dry_run
        
        self.execution_history = []
    
    async def execute_arbitrage(
        self,
        opportunity: ArbitrageOpportunity,
        simulation: SimulationResult,
        max_slippage_pct: Decimal = Decimal("0.02")  # 2%
    ) -> ExecutionResult:
        """
        Execute complete arbitrage strategy.
        
        Strategy:
        1. Execute options spread first (faster, more liquid)
        2. If spread fills, execute Polymarket position
        3. Monitor both positions
        4. If one leg fails, close the other
        
        Args:
            opportunity: Arbitrage opportunity to execute
            simulation: Simulation results for sizing
            max_slippage_pct: Maximum acceptable slippage
            
        Returns:
            Combined execution result
        """
        logger.info(
            f"Executing arbitrage {opportunity.id}: "
            f"Expected profit ${opportunity.expected_profit:.2f}"
        )
        
        if self.dry_run:
            logger.info("DRY RUN - No real orders will be placed")
            return self._simulate_execution(opportunity, simulation)
        
        pm_contract = opportunity.polymarket_contract
        spread = opportunity.options_spread
        size = simulation.recommended_size
        
        if size == 0:
            logger.warning("Recommended size is 0, aborting")
            return ExecutionResult(
                opportunity_id=opportunity.id,
                polymarket_filled=False,
                options_filled=False,
                total_cost=Decimal(0),
                execution_time=datetime.now(),
                slippage=Decimal(0),
                status="failed"
            )
        
        start_time = datetime.now()
        
        try:
            # Step 1: Execute options spread
            logger.info("Executing options spread...")
            
            max_debit = spread.net_cost * (1 + max_slippage_pct)
            options_result = await self.alpaca_executor.execute_spread(
                spread=spread,
                qty=size,
                max_net_debit=max_debit
            )
            
            if not options_result.options_filled:
                logger.error("Options spread failed to fill")
                return ExecutionResult(
                    opportunity_id=opportunity.id,
                    polymarket_filled=False,
                    options_filled=False,
                    total_cost=Decimal(0),
                    execution_time=datetime.now(),
                    slippage=Decimal(0),
                    status="failed"
                )
            
            logger.info("Options spread filled successfully")
            
            # Step 2: Execute Polymarket position
            logger.info("Executing Polymarket position...")
            
            max_pm_price = pm_contract.yes_price * (1 + max_slippage_pct)
            pm_result = await self.pm_executor.execute_position(
                contract=pm_contract,
                size=Decimal(str(size)),
                max_price=max_pm_price,
                use_limit=True
            )
            
            if not pm_result.polymarket_filled:
                logger.error("Polymarket position failed to fill")
                logger.warning("Unwinding options position...")
                # TODO: Implement unwind logic
                
                return ExecutionResult(
                    opportunity_id=opportunity.id,
                    polymarket_filled=False,
                    options_filled=True,
                    options_fill_prices=options_result.options_fill_prices,
                    total_cost=options_result.total_cost,
                    execution_time=datetime.now(),
                    slippage=options_result.slippage,
                    status="partial"
                )
            
            logger.info("Polymarket position filled successfully")
            
            # Step 3: Calculate combined results
            total_cost = pm_result.total_cost + options_result.total_cost
            total_slippage = pm_result.slippage + options_result.slippage
            
            result = ExecutionResult(
                opportunity_id=opportunity.id,
                polymarket_filled=True,
                polymarket_fill_price=pm_result.polymarket_fill_price,
                options_filled=True,
                options_fill_prices=options_result.options_fill_prices,
                total_cost=total_cost,
                execution_time=datetime.now(),
                slippage=total_slippage,
                status="success"
            )
            
            self.execution_history.append(result)
            
            logger.info(
                f"Arbitrage executed successfully! "
                f"Total cost: ${total_cost:.2f}, Slippage: ${total_slippage:.2f}"
            )
            
            return result
            
        except Exception as e:
            logger.error(f"Execution failed: {e}")
            return ExecutionResult(
                opportunity_id=opportunity.id,
                polymarket_filled=False,
                options_filled=False,
                total_cost=Decimal(0),
                execution_time=datetime.now(),
                slippage=Decimal(0),
                status="failed"
            )
    
    def _simulate_execution(
        self,
        opportunity: ArbitrageOpportunity,
        simulation: SimulationResult
    ) -> ExecutionResult:
        """Simulate execution for dry run"""
        logger.info("=== DRY RUN SIMULATION ===")
        logger.info(f"Would execute {simulation.recommended_size} contracts")
        logger.info(f"Expected P&L: ${simulation.expected_pnl:.2f}")
        logger.info(f"Total costs: ${simulation.total_costs:.2f}")
        logger.info(f"PM slippage: ${simulation.expected_slippage_polymarket:.2f}")
        logger.info(f"Options slippage: ${simulation.expected_slippage_options:.2f}")
        
        return ExecutionResult(
            opportunity_id=opportunity.id,
            polymarket_filled=True,
            polymarket_fill_price=opportunity.polymarket_contract.yes_price,
            options_filled=True,
            options_fill_prices={
                "long": float(opportunity.options_spread.long_leg.ask),
                "short": float(opportunity.options_spread.short_leg.bid)
            },
            total_cost=simulation.total_costs,
            execution_time=datetime.now(),
            slippage=simulation.expected_slippage_polymarket + simulation.expected_slippage_options,
            status="success"
        )
    
    async def execute_batch(
        self,
        opportunities: list,
        simulations: list,
        max_concurrent: int = 3
    ) -> list:
        """
        Execute multiple arbitrage opportunities.
        
        Args:
            opportunities: List of ArbitrageOpportunity
            simulations: Corresponding SimulationResults
            max_concurrent: Maximum concurrent executions
            
        Returns:
            List of ExecutionResults
        """
        results = []
        semaphore = asyncio.Semaphore(max_concurrent)
        
        async def execute_with_semaphore(opp, sim):
            async with semaphore:
                return await self.execute_arbitrage(opp, sim)
        
        tasks = [
            execute_with_semaphore(opp, sim)
            for opp, sim in zip(opportunities, simulations)
        ]
        
        results = await asyncio.gather(*tasks)
        
        return results
    
    def get_execution_summary(self) -> dict:
        """Get summary of all executions"""
        if not self.execution_history:
            return {"total": 0, "successful": 0, "failed": 0}
        
        successful = sum(1 for r in self.execution_history if r.status == "success")
        failed = sum(1 for r in self.execution_history if r.status == "failed")
        partial = sum(1 for r in self.execution_history if r.status == "partial")
        
        total_slippage = sum(r.slippage for r in self.execution_history)
        total_cost = sum(r.total_cost for r in self.execution_history)
        
        return {
            "total": len(self.execution_history),
            "successful": successful,
            "failed": failed,
            "partial": partial,
            "total_slippage": float(total_slippage),
            "total_cost": float(total_cost)
        }
