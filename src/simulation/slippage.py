"""
Slippage modeling for Polymarket and options markets.
"""
from decimal import Decimal
from typing import List, Tuple
import logging

logger = logging.getLogger("ArbLogic.Slippage")


class PolymarketSlippageModel:
    """Model slippage on Polymarket orders"""
    
    def __init__(
        self,
        base_fee_rate: Decimal = Decimal("0.02"),  # 2% trading fee
        liquidity_impact_factor: Decimal = Decimal("0.001")  # Impact per $1000 order
    ):
        """
        Initialize Polymarket slippage model.
        
        Args:
            base_fee_rate: Base trading fee (as decimal)
            liquidity_impact_factor: Price impact per $1000 of order size
        """
        self.base_fee_rate = base_fee_rate
        self.liquidity_impact_factor = liquidity_impact_factor
    
    def calculate_slippage(
        self,
        order_size: Decimal,
        current_price: Decimal,
        available_liquidity: Decimal,
        side: str = "buy"
    ) -> Tuple[Decimal, Decimal]:
        """
        Calculate expected slippage for a Polymarket order.
        
        Args:
            order_size: Size of order in dollars
            current_price: Current market price (0-1)
            available_liquidity: Available liquidity in market
            side: "buy" or "sell"
            
        Returns:
            Tuple of (effective_price, total_cost_with_fees)
        """
        # Base trading fee
        trading_fee = order_size * self.base_fee_rate
        
        # Calculate price impact based on order size vs liquidity
        if available_liquidity > 0:
            liquidity_ratio = order_size / available_liquidity
            # Non-linear impact: larger orders have disproportionate impact
            price_impact = liquidity_ratio ** Decimal("1.5") * current_price * Decimal("0.1")
        else:
            price_impact = current_price * Decimal("0.05")  # Assume 5% if no liquidity data
        
        # Apply impact direction
        if side == "buy":
            effective_price = current_price + price_impact
        else:
            effective_price = current_price - price_impact
        
        # Clamp to valid range [0, 1]
        effective_price = max(Decimal(0), min(Decimal(1), effective_price))
        
        # Total cost
        total_cost = order_size + trading_fee
        
        logger.debug(
            f"PM slippage: order=${order_size}, price={current_price:.4f} -> "
            f"effective={effective_price:.4f}, impact={price_impact:.4f}, "
            f"fee=${trading_fee:.2f}"
        )
        
        return effective_price, total_cost
    
    def calculate_orderbook_slippage(
        self,
        order_size: Decimal,
        orderbook: List[Tuple[Decimal, Decimal]],
        side: str = "buy"
    ) -> Tuple[Decimal, Decimal]:
        """
        Calculate slippage based on actual orderbook data.
        
        Args:
            order_size: Number of contracts to buy/sell
            orderbook: List of (price, size) tuples (asks for buy, bids for sell)
            side: "buy" or "sell"
            
        Returns:
            Tuple of (average_fill_price, total_cost_with_fees)
        """
        remaining = order_size
        total_cost = Decimal(0)
        
        for price, size in orderbook:
            if remaining <= 0:
                break
            
            fill_size = min(remaining, size)
            total_cost += fill_size * price
            remaining -= fill_size
        
        if remaining > 0:
            logger.warning(f"Insufficient orderbook liquidity: {remaining} unfilled")
            # Assume worst case for unfilled portion
            if orderbook:
                worst_price = orderbook[-1][0] * Decimal("1.1")  # 10% worse
            else:
                worst_price = Decimal("0.9") if side == "buy" else Decimal("0.1")
            total_cost += remaining * worst_price
        
        avg_price = total_cost / order_size if order_size > 0 else Decimal(0)
        trading_fee = total_cost * self.base_fee_rate
        
        return avg_price, total_cost + trading_fee


class OptionsSlippageModel:
    """Model slippage on options orders"""
    
    def __init__(
        self,
        commission_per_contract: Decimal = Decimal("0.65"),  # Per contract
        min_commission: Decimal = Decimal("1.00"),
        spread_capture_rate: Decimal = Decimal("0.5")  # How much of spread we pay
    ):
        """
        Initialize options slippage model.
        
        Args:
            commission_per_contract: Commission per options contract
            min_commission: Minimum commission per order
            spread_capture_rate: Fraction of bid-ask spread paid (0-1)
        """
        self.commission_per_contract = commission_per_contract
        self.min_commission = min_commission
        self.spread_capture_rate = spread_capture_rate
    
    def calculate_slippage(
        self,
        contracts: int,
        bid: Decimal,
        ask: Decimal,
        side: str = "buy",
        volume: int = 0
    ) -> Tuple[Decimal, Decimal]:
        """
        Calculate expected slippage for options order.
        
        Args:
            contracts: Number of contracts
            bid: Bid price
            ask: Ask price
            side: "buy" or "sell"
            volume: Recent volume (for liquidity assessment)
            
        Returns:
            Tuple of (effective_price_per_contract, total_cost)
        """
        mid = (bid + ask) / 2
        spread = ask - bid
        
        # Base execution price
        if side == "buy":
            # Pay somewhere between mid and ask
            effective_price = mid + (spread * self.spread_capture_rate / 2)
        else:
            # Receive somewhere between mid and bid
            effective_price = mid - (spread * self.spread_capture_rate / 2)
        
        # Liquidity impact for large orders
        if volume > 0 and contracts > volume * 0.1:  # Order > 10% of daily volume
            liquidity_penalty = spread * Decimal("0.2")  # Extra 20% of spread
            if side == "buy":
                effective_price += liquidity_penalty
            else:
                effective_price -= liquidity_penalty
        
        # Commission
        commission = max(
            self.min_commission,
            contracts * self.commission_per_contract
        )
        
        # Total cost (per contract is price * 100 for standard contracts)
        notional_per_contract = effective_price * 100
        total_cost = (notional_per_contract * contracts) + commission
        
        logger.debug(
            f"Options slippage: {contracts} contracts, "
            f"bid/ask={bid:.2f}/{ask:.2f}, "
            f"effective={effective_price:.2f}, commission=${commission:.2f}"
        )
        
        return effective_price, total_cost
    
    def calculate_spread_slippage(
        self,
        contracts: int,
        long_leg_bid: Decimal,
        long_leg_ask: Decimal,
        short_leg_bid: Decimal,
        short_leg_ask: Decimal,
        long_leg_volume: int = 0,
        short_leg_volume: int = 0
    ) -> Tuple[Decimal, Decimal]:
        """
        Calculate slippage for a full spread (both legs).
        
        Args:
            contracts: Number of spread contracts
            long_leg_bid/ask: Long leg prices
            short_leg_bid/ask: Short leg prices
            long_leg_volume: Long leg volume
            short_leg_volume: Short leg volume
            
        Returns:
            Tuple of (net_debit_per_spread, total_cost)
        """
        # Long leg: buying (pay ask or worse)
        long_price, long_cost = self.calculate_slippage(
            contracts, long_leg_bid, long_leg_ask, side="buy", volume=long_leg_volume
        )
        
        # Short leg: selling (receive bid or worse)
        short_price, short_cost = self.calculate_slippage(
            contracts, short_leg_bid, short_leg_ask, side="sell", volume=short_leg_volume
        )
        
        # Net debit per spread
        net_debit = long_price - short_price
        
        # Total cost (costs are positive, credits are negative)
        # For spread, we pay long_cost and receive short premium (minus commission)
        total_cost = long_cost - (short_price * 100 * contracts - self.commission_per_contract * contracts)
        
        logger.debug(
            f"Spread slippage: net_debit=${net_debit:.2f}/spread, "
            f"total_cost=${total_cost:.2f}"
        )
        
        return net_debit, total_cost


class MarketMakingModel:
    """
    Placeholder for market making strategies.
    
    In real implementation, this would model:
    - Providing liquidity to capture spread
    - Inventory risk management
    - Optimal quoting strategies
    """
    
    def __init__(self):
        self.target_spread_capture = Decimal("0.5")  # Capture 50% of spread
    
    def estimate_spread_revenue(
        self,
        volume: Decimal,
        bid_ask_spread: Decimal,
        hold_time_minutes: int = 30
    ) -> Decimal:
        """
        Estimate potential revenue from market making.
        
        Args:
            volume: Expected volume to make market on
            bid_ask_spread: Current bid-ask spread
            hold_time_minutes: Expected time holding inventory
            
        Returns:
            Expected revenue from spread capture
        """
        # Simple model: capture portion of spread on traded volume
        spread_revenue = volume * bid_ask_spread * self.target_spread_capture
        
        # Discount for inventory risk (longer hold = more risk)
        risk_discount = Decimal("0.01") * hold_time_minutes / 60  # 1% per hour
        spread_revenue *= (1 - risk_discount)
        
        return spread_revenue
