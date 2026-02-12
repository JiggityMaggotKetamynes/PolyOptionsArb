"""
Construct and analyze options spreads (call spreads, put spreads).
"""
from typing import List, Optional
from decimal import Decimal
import logging

from ..utils.models import OptionsContract, Spread

logger = logging.getLogger("ArbLogic.Spreads")


class SpreadBuilder:
    """Build options spreads for arbitrage detection"""
    
    @staticmethod
    def create_call_spread(
        long_call: OptionsContract,
        short_call: OptionsContract,
        use_mid: bool = True
    ) -> Spread:
        """
        Create a bull call spread (long lower strike, short higher strike).
        
        Args:
            long_call: Lower strike call (buy)
            short_call: Higher strike call (sell)
            use_mid: Use mid price instead of bid/ask
            
        Returns:
            Spread object
        """
        if long_call.strike >= short_call.strike:
            raise ValueError("Long call strike must be lower than short call strike")
        
        if long_call.option_type != "call" or short_call.option_type != "call":
            raise ValueError("Both contracts must be calls")
        
        # Calculate net cost (debit)
        if use_mid:
            net_cost = long_call.mid - short_call.mid
        else:
            # Conservative: buy at ask, sell at bid
            net_cost = long_call.ask - short_call.bid
        
        # Calculate payoffs
        max_profit = short_call.strike - long_call.strike - net_cost
        max_loss = net_cost
        breakeven = long_call.strike + net_cost
        
        return Spread(
            spread_type="call_spread",
            long_leg=long_call,
            short_leg=short_call,
            net_cost=net_cost,
            max_profit=max_profit,
            max_loss=max_loss,
            breakeven=breakeven
        )
    
    @staticmethod
    def create_put_spread(
        long_put: OptionsContract,
        short_put: OptionsContract,
        use_mid: bool = True
    ) -> Spread:
        """
        Create a bear put spread (long higher strike, short lower strike).
        
        Args:
            long_put: Higher strike put (buy)
            short_put: Lower strike put (sell)
            use_mid: Use mid price instead of bid/ask
            
        Returns:
            Spread object
        """
        if long_put.strike <= short_put.strike:
            raise ValueError("Long put strike must be higher than short put strike")
        
        if long_put.option_type != "put" or short_put.option_type != "put":
            raise ValueError("Both contracts must be puts")
        
        # Calculate net cost (debit)
        if use_mid:
            net_cost = long_put.mid - short_put.mid
        else:
            # Conservative: buy at ask, sell at bid
            net_cost = long_put.ask - short_put.bid
        
        # Calculate payoffs
        max_profit = long_put.strike - short_put.strike - net_cost
        max_loss = net_cost
        breakeven = long_put.strike - net_cost
        
        return Spread(
            spread_type="put_spread",
            long_leg=long_put,
            short_leg=short_put,
            net_cost=net_cost,
            max_profit=max_profit,
            max_loss=max_loss,
            breakeven=breakeven
        )
    
    @staticmethod
    def find_optimal_spreads(
        options: List[OptionsContract],
        target_strike: Decimal,
        spread_type: str,
        max_width: Optional[Decimal] = None
    ) -> List[Spread]:
        """
        Find optimal spreads with long leg AT the target strike.
        Creates tight binary-like payoffs that match Polymarket threshold structure.
        
        Args:
            options: List of options contracts
            target_strike: Target strike price (MUST match Polymarket threshold)
            spread_type: "call_spread" or "put_spread"
            max_width: Maximum spread width (default: 2% of target)
            
        Returns:
            List of viable spreads sorted by tightness (smallest width first)
        """
        spreads = []
        
        if max_width is None:
            max_width = target_strike * Decimal("0.02")  # Default 2% max width
        
        if spread_type == "call_spread":
            # Find calls near target
            calls = [o for o in options if o.option_type == "call"]
            calls.sort(key=lambda x: x.strike)
            
            # Find the call AT or closest to threshold (for SHORT leg)
            # We sell at threshold, buy one strike below
            short_call = None
            min_distance = None
            for call in calls:
                distance = abs(call.strike - target_strike)
                if min_distance is None or distance < min_distance:
                    min_distance = distance
                    short_call = call
                    # If we found exact match, stop
                    if distance == 0:
                        break
            
            if short_call is None:
                logger.warning(f"No calls found near ${target_strike}")
                return []
            
            # Find long legs (strikes just below the short leg)
            # Prefer tightest spreads for binary-like payoff
            potential_longs = [c for c in calls if c.strike < short_call.strike]
            potential_longs.sort(key=lambda x: x.strike, reverse=True)  # Closest first
            
            for long_call in potential_longs:
                width = short_call.strike - long_call.strike
                if width > max_width:
                    break
                
                try:
                    spread = SpreadBuilder.create_call_spread(
                        long_call, short_call, use_mid=False
                    )
                    if spread.net_cost > 0:  # Valid debit spread
                        spreads.append(spread)
                except Exception as e:
                    logger.debug(f"Failed to create spread: {e}")
        
        elif spread_type == "put_spread":
            # Find puts near target
            puts = [o for o in options if o.option_type == "put"]
            puts.sort(key=lambda x: x.strike, reverse=True)
            
            # Find the put AT or closest to threshold (for SHORT leg)
            # We sell at threshold, buy one strike above
            short_put = None
            min_distance = None
            for put in puts:
                distance = abs(put.strike - target_strike)
                if min_distance is None or distance < min_distance:
                    min_distance = distance
                    short_put = put
                    if distance == 0:
                        break
            
            if short_put is None:
                logger.warning(f"No puts found near ${target_strike}")
                return []
            
            # Find long legs (strikes just above the short leg)
            potential_longs = [p for p in puts if p.strike > short_put.strike]
            potential_longs.sort(key=lambda x: x.strike)  # Closest first
            
            for long_put in potential_longs:
                width = long_put.strike - short_put.strike
                if width > max_width:
                    break
                
                try:
                    spread = SpreadBuilder.create_put_spread(
                        long_put, short_put, use_mid=False
                    )
                    if spread.net_cost > 0:  # Valid debit spread
                        spreads.append(spread)
                except Exception as e:
                    logger.debug(f"Failed to create spread: {e}")
        
        # Sort by spread width (tightest first = most binary-like)
        spreads.sort(key=lambda s: s.short_leg.strike - s.long_leg.strike 
                     if spread_type == "call_spread" 
                     else s.long_leg.strike - s.short_leg.strike)
        
        logger.info(
            f"Found {len(spreads)} viable {spread_type}s at ${target_strike}. "
            f"Tightest width: ${spreads[0].short_leg.strike - spreads[0].long_leg.strike if spreads else 'N/A'}"
        )
        return spreads
