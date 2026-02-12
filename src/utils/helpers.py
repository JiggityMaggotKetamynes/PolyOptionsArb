"""
Utility functions for the arbitrage system.
"""
from datetime import datetime, timedelta
from decimal import Decimal
import logging
from typing import Optional


def setup_logging(log_file: Optional[str] = None) -> logging.Logger:
    """Set up structured logging"""
    logger = logging.getLogger("ArbLogic")
    logger.setLevel(logging.INFO)
    
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # Console handler
    ch = logging.StreamHandler()
    ch.setFormatter(formatter)
    logger.addHandler(ch)
    
    # File handler if specified
    if log_file:
        fh = logging.FileHandler(log_file)
        fh.setFormatter(formatter)
        logger.addHandler(fh)
    
    return logger


def get_tomorrow_expiry() -> datetime:
    """Get tomorrow's market close (4PM ET)"""
    tomorrow = datetime.now() + timedelta(days=1)
    return tomorrow.replace(hour=16, minute=0, second=0, microsecond=0)


def calculate_spread_payoff(
    spot_price: Decimal,
    long_strike: Decimal,
    short_strike: Decimal,
    spread_type: str,
    net_cost: Decimal
) -> Decimal:
    """
    Calculate payoff of an options spread at expiration.
    
    Args:
        spot_price: Final price of underlying
        long_strike: Strike of long option
        short_strike: Strike of short option
        spread_type: "call_spread" or "put_spread"
        net_cost: Net debit paid for spread
    
    Returns:
        Net P&L of the spread
    """
    if spread_type == "call_spread":
        # Long lower strike call, short higher strike call
        long_payoff = max(Decimal(0), spot_price - long_strike)
        short_payoff = max(Decimal(0), spot_price - short_strike)
        gross_payoff = long_payoff - short_payoff
    elif spread_type == "put_spread":
        # Long higher strike put, short lower strike put
        long_payoff = max(Decimal(0), long_strike - spot_price)
        short_payoff = max(Decimal(0), short_strike - spot_price)
        gross_payoff = long_payoff - short_payoff
    else:
        raise ValueError(f"Unknown spread type: {spread_type}")
    
    return gross_payoff - net_cost


def calculate_polymarket_payoff(
    spot_price: Decimal,
    threshold: Decimal,
    condition: str,
    position: str,
    entry_price: Decimal
) -> Decimal:
    """
    Calculate Polymarket payoff at expiration.
    
    Args:
        spot_price: Final price of underlying
        threshold: Threshold price for the event
        condition: "above" or "below"
        position: "yes" or "no"
        entry_price: Price paid for position (0-1)
    
    Returns:
        Net P&L (payout - cost)
    """
    # Determine if event occurred
    event_occurred = (
        (condition == "above" and spot_price > threshold) or
        (condition == "below" and spot_price < threshold)
    )
    
    # Calculate payout
    if (event_occurred and position == "yes") or (not event_occurred and position == "no"):
        payout = Decimal(1)
    else:
        payout = Decimal(0)
    
    return payout - entry_price


def format_currency(amount: Decimal) -> str:
    """Format decimal as currency"""
    return f"${amount:,.2f}"


def calculate_total_costs(
    polymarket_size: Decimal,
    polymarket_fee_rate: Decimal,
    options_contracts: int,
    options_commission_per_contract: Decimal,
    options_spread_cost: Decimal
) -> dict:
    """
    Calculate total transaction costs.
    
    Returns:
        Dictionary with cost breakdown
    """
    polymarket_fees = polymarket_size * polymarket_fee_rate
    options_commissions = options_contracts * options_commission_per_contract
    options_spread = options_contracts * options_spread_cost * 100  # Per contract
    
    return {
        "polymarket_fees": polymarket_fees,
        "options_commissions": options_commissions,
        "options_spread_cost": options_spread,
        "total": polymarket_fees + options_commissions + options_spread
    }
