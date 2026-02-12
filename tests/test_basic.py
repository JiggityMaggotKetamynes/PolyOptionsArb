"""
Unit tests for the arbitrage system.
"""
import pytest
from decimal import Decimal
from datetime import datetime, timedelta

from src.utils.models import PolymarketContract, OptionsContract, Spread
from src.arbitrage.spreads import SpreadBuilder


def test_call_spread_creation():
    """Test creating a call spread"""
    long_call = OptionsContract(
        symbol="SPY_100C",
        underlying="SPY",
        strike=Decimal("100"),
        expiration=datetime.now() + timedelta(days=1),
        option_type="call",
        bid=Decimal("5.00"),
        ask=Decimal("5.10"),
        mid=Decimal("5.05"),
        volume=100,
        open_interest=500
    )
    
    short_call = OptionsContract(
        symbol="SPY_105C",
        underlying="SPY",
        strike=Decimal("105"),
        expiration=datetime.now() + timedelta(days=1),
        option_type="call",
        bid=Decimal("2.00"),
        ask=Decimal("2.10"),
        mid=Decimal("2.05"),
        volume=100,
        open_interest=500
    )
    
    spread = SpreadBuilder.create_call_spread(long_call, short_call, use_mid=True)
    
    assert spread.spread_type == "call_spread"
    assert spread.net_cost == Decimal("3.00")  # 5.05 - 2.05
    assert spread.max_profit == Decimal("2.00")  # 5 - 3
    assert spread.breakeven == Decimal("103.00")  # 100 + 3


def test_polymarket_contract():
    """Test Polymarket contract model"""
    contract = PolymarketContract(
        contract_id="test_123",
        question="Will SPY close above $500?",
        end_date=datetime.now() + timedelta(days=1),
        yes_price=Decimal("0.60"),
        no_price=Decimal("0.40"),
        yes_liquidity=Decimal("10000"),
        no_liquidity=Decimal("10000"),
        threshold=Decimal("500"),
        ticker="SPY",
        condition="above"
    )
    
    assert contract.ticker == "SPY"
    assert contract.threshold == Decimal("500")
    assert contract.condition == "above"
    assert contract.yes_price + contract.no_price == Decimal("1.00")


# Add more tests for each module
