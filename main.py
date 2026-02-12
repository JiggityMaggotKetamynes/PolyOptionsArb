"""
Main orchestration script for the arbitrage system.
"""
import asyncio
import yaml
from decimal import Decimal
from pathlib import Path
import sys

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

from src.data_fetchers import PolymarketFetcher, OptionsChainFetcher
from src.arbitrage import ArbitrageDetector
from src.simulation import ScenarioSimulator
from src.execution import PolymarketExecutor, AlpacaExecutor, ExecutionCoordinator
from src.monitoring import setup_logger, PerformanceMonitor, AlertManager
from src.risk import RiskLimitManager


async def main():
    """Main execution loop"""
    
    # Load configuration
    with open("config/settings.yaml", 'r') as f:
        config = yaml.safe_load(f)
    
    # Setup logging
    logger = setup_logger(
        "ArbLogic",
        config["logging"]["file"],
        level=config["logging"]["level"]
    )
    logger.info("=== Starting Polymarket-Options Arbitrage System ===")
    
    # Initialize monitoring
    performance = PerformanceMonitor()
    alerts = AlertManager()
    
    # Initialize risk management
    risk_manager = RiskLimitManager(
        max_concurrent_positions=config["risk"]["max_concurrent_positions"],
        max_daily_loss=Decimal(str(config["risk"]["max_daily_loss"])),
        stop_loss_pct=Decimal(str(config["risk"]["stop_loss_pct"]))
    )
    
    # Initialize data fetchers
    pm_fetcher = PolymarketFetcher(api_key=config["polymarket"]["api_key"])
    options_fetcher = OptionsChainFetcher(
        alpaca_key=config["alpaca"]["api_key"],
        alpaca_secret=config["alpaca"]["api_secret"],
        use_paper=config["alpaca"]["use_paper"]
    )
    
    # Initialize arbitrage detector
    detector = ArbitrageDetector(
        min_profit_threshold=Decimal(str(config["detection"]["min_profit_threshold"])),
        min_confidence=config["detection"]["min_confidence"]
    )
    
    # Initialize simulator
    simulator = ScenarioSimulator(capital=Decimal(str(config["trading"]["max_capital"])))
    
    # Initialize executors
    pm_executor = PolymarketExecutor(
        api_key=config["polymarket"]["api_key"],
        private_key=config["polymarket"]["private_key"],
        chain_id=config["polymarket"]["chain_id"]
    )
    
    alpaca_executor = AlpacaExecutor(
        api_key=config["alpaca"]["api_key"],
        api_secret=config["alpaca"]["api_secret"],
        use_paper=config["alpaca"]["use_paper"]
    )
    
    coordinator = ExecutionCoordinator(
        pm_executor=pm_executor,
        alpaca_executor=alpaca_executor,
        dry_run=True  # Set to False for live trading
    )
    
    logger.info("All components initialized")
    
    # Main loop
    try:
        while True:
            logger.info("Starting scan cycle...")
            
            # Step 1: Fetch Polymarket contracts
            logger.info("Fetching Polymarket contracts...")
            pm_contracts = await pm_fetcher.get_tomorrow_threshold_markets(
                tickers=config["markets"]["tickers"]
            )
            logger.info(f"Found {len(pm_contracts)} Polymarket contracts")
            
            if not pm_contracts:
                logger.info("No contracts found, waiting...")
                await asyncio.sleep(config["markets"]["refresh_interval"])
                continue
            
            # Step 2: Fetch options chains
            logger.info("Fetching options chains...")
            options_by_ticker = {}
            
            for ticker in config["markets"]["tickers"]:
                try:
                    options = await options_fetcher.get_tomorrow_options_chain(
                        ticker, source="alpaca"
                    )
                    if options:
                        options_by_ticker[ticker] = options
                        logger.info(f"Fetched {len(options)} options for {ticker}")
                except Exception as e:
                    logger.error(f"Failed to fetch options for {ticker}: {e}")
            
            # Step 3: Detect arbitrage opportunities
            logger.info("Detecting arbitrage opportunities...")
            opportunities = detector.detect_all_opportunities(
                pm_contracts=pm_contracts,
                options_by_ticker=options_by_ticker
            )
            
            for opp in opportunities:
                performance.record_opportunity()
            
            logger.info(f"Detected {len(opportunities)} opportunities")
            
            if not opportunities:
                logger.info("No opportunities found, waiting...")
                await asyncio.sleep(config["markets"]["refresh_interval"])
                continue
            
            # Step 4: Simulate opportunities
            logger.info("Simulating opportunities...")
            simulations = simulator.batch_simulate(opportunities)
            
            # Filter to positive expected P&L
            viable_pairs = [
                (opp, sim) for opp, sim in zip(opportunities, simulations)
                if sim.expected_pnl > 0 and sim.recommended_size > 0
            ]
            
            logger.info(f"{len(viable_pairs)} viable opportunities after simulation")
            
            if not viable_pairs:
                logger.info("No viable opportunities, waiting...")
                await asyncio.sleep(config["markets"]["refresh_interval"])
                continue
            
            # Step 5: Execute (if not dry run and risk limits allow)
            for opp, sim in viable_pairs[:3]:  # Execute top 3
                # Check risk limits
                can_open, reason = risk_manager.can_open_position(
                    sim.total_costs
                )
                
                if not can_open:
                    logger.warning(f"Risk limit blocked: {reason}")
                    alerts.alert("WARNING", f"Position blocked: {reason}")
                    continue
                
                logger.info(f"Executing opportunity {opp.id}...")
                logger.info(f"Expected P&L: ${sim.expected_pnl:.2f}")
                logger.info(f"Size: {sim.recommended_size} contracts")
                
                result = await coordinator.execute_arbitrage(opp, sim)
                
                if result.status == "success":
                    logger.info(f"Execution successful!")
                    alerts.alert("INFO", f"Successful execution: ${sim.expected_pnl:.2f} expected")
                    
                    # Register with risk manager
                    risk_manager.register_position(
                        position_id=opp.id,
                        size=Decimal(str(sim.recommended_size)),
                        entry_value=result.total_cost
                    )
                    
                    # Record performance
                    performance.record_execution(
                        success=True,
                        pnl=sim.expected_pnl,
                        slippage=result.slippage,
                        fees=sim.total_costs,
                        execution_time_seconds=10.0  # Placeholder
                    )
                else:
                    logger.error(f"Execution failed: {result.status}")
                    alerts.alert("ERROR", f"Execution failed", {"opportunity": opp.id})
                    
                    performance.record_execution(
                        success=False,
                        pnl=Decimal(0),
                        slippage=Decimal(0),
                        fees=Decimal(0),
                        execution_time_seconds=10.0
                    )
            
            # Step 6: Print summary and wait
            performance.print_summary()
            logger.info(f"Risk Summary: {risk_manager.get_risk_summary()}")
            
            logger.info(f"Waiting {config['markets']['refresh_interval']}s before next scan...")
            await asyncio.sleep(config["markets"]["refresh_interval"])
            
    except KeyboardInterrupt:
        logger.info("Shutdown requested")
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        alerts.alert("CRITICAL", f"System error: {str(e)}")
    finally:
        # Final summary
        logger.info("=== Final Performance Summary ===")
        performance.print_summary()
        performance.save_to_file("data/logs/performance.json")
        
        logger.info("=== Execution Summary ===")
        exec_summary = coordinator.get_execution_summary()
        for key, value in exec_summary.items():
            logger.info(f"{key}: {value}")
        
        logger.info("System shutdown complete")


if __name__ == "__main__":
    asyncio.run(main())
