"""
Data models for the arbitrage system using Pydantic.
"""
from pydantic import BaseModel, Field
from typing import Optional, Literal
from datetime import datetime
from decimal import Decimal


class PolymarketContract(BaseModel):
    """Polymarket contract data"""
    contract_id: str
    question: str
    end_date: datetime
    yes_price: Decimal = Field(description="Price for YES outcome (0-1)")
    no_price: Decimal = Field(description="Price for NO outcome (0-1)")
    yes_liquidity: Decimal
    no_liquidity: Decimal
    threshold: Optional[Decimal] = Field(None, description="Price threshold for the event")
    ticker: Optional[str] = Field(None, description="Underlying ticker")
    condition: Optional[Literal["above", "below"]] = None


class OptionsContract(BaseModel):
    """Options contract data"""
    symbol: str
    underlying: str
    strike: Decimal
    expiration: datetime
    option_type: Literal["call", "put"]
    bid: Decimal
    ask: Decimal
    mid: Decimal
    volume: int
    open_interest: int
    implied_volatility: Optional[Decimal] = None


class Spread(BaseModel):
    """Options spread (call or put spread)"""
    spread_type: Literal["call_spread", "put_spread"]
    long_leg: OptionsContract
    short_leg: OptionsContract
    net_cost: Decimal = Field(description="Net debit to enter spread")
    max_profit: Decimal
    max_loss: Decimal
    breakeven: Decimal


class ArbitrageOpportunity(BaseModel):
    """Detected arbitrage opportunity"""
    id: str
    timestamp: datetime
    polymarket_contract: PolymarketContract
    options_spread: Spread
    expected_profit: Decimal
    confidence_score: float = Field(ge=0, le=1)
    risk_metrics: dict


class ExecutionResult(BaseModel):
    """Result of executing an arbitrage trade"""
    opportunity_id: str
    polymarket_filled: bool
    polymarket_fill_price: Optional[Decimal] = None
    options_filled: bool
    options_fill_prices: Optional[dict] = None
    total_cost: Decimal
    execution_time: datetime
    slippage: Decimal
    status: Literal["success", "partial", "failed"]


class SimulationResult(BaseModel):
    """Results from simulating an arbitrage opportunity"""
    opportunity_id: str
    scenarios: dict = Field(description="P&L under different scenarios")
    expected_pnl: Decimal
    worst_case_pnl: Decimal
    best_case_pnl: Decimal
    expected_slippage_polymarket: Decimal
    expected_slippage_options: Decimal
    total_costs: Decimal
    recommended_size: int
