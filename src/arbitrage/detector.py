"""
Core arbitrage detection logic.
Identifies opportunities between Polymarket and options spreads.
"""
from typing import List, Optional
from decimal import Decimal
from datetime import datetime
import logging
import uuid

from ..utils.models import (
    PolymarketContract,
    OptionsContract,
    Spread,
    ArbitrageOpportunity
)
from .spreads import SpreadBuilder

logger = logging.getLogger("ArbLogic.Detector")


class ArbitrageDetector:
    """Detect arbitrage opportunities between Polymarket and options"""
    
    def __init__(
        self,
        min_profit_threshold: Decimal = Decimal("0.05"),
        min_confidence: float = 0.7
    ):
        """
        Initialize detector.
        
        Args:
            min_profit_threshold: Minimum expected profit to flag opportunity
            min_confidence: Minimum confidence score (0-1)
        """
        self.min_profit_threshold = min_profit_threshold
        self.min_confidence = min_confidence
        self.spread_builder = SpreadBuilder()
    
    def detect_call_spread_arbitrage(
        self,
        pm_contract: PolymarketContract,
        options: List[OptionsContract]
    ) -> List[ArbitrageOpportunity]:
        """
        Detect arbitrage using call spreads for "above threshold" events.
        
        Strategy:
        - Polymarket: Buy YES on "stock > threshold" (pays $1 if above)
        - Options: Buy call spread with long leg below threshold, short leg AT threshold
          - Long $(K-Δ) call, Short $K call where K = threshold
          - If stock > K: Spread pays Δ (max width), PM pays $1 → Both win
          - If stock between (K-Δ) and K: Spread pays partial, PM pays $0 → Spread only
          - If stock < K-Δ: Both expire worthless
        
        Arbitrage exists when:
        - (Options spread + PM YES) expected payout > cost
        - AND this combination is MORE attractive than buying PM NO
        - The spread acts as a proxy for the price movement, augmenting PM position
        
        Args:
            pm_contract: Polymarket contract (condition="above")
            options: Options chain for underlying
            
        Returns:
            List of detected opportunities
        """
        if pm_contract.condition != "above":
            return []
        
        opportunities = []
        
        # Find call spreads with long leg AT threshold (tightest width preferred)
        spreads = self.spread_builder.find_optimal_spreads(
            options=options,
            target_strike=pm_contract.threshold,
            spread_type="call_spread",
            max_width=pm_contract.threshold * Decimal("0.02")  # Max 2% width for binary-like payoff
        )
        
        for spread in spreads:
            # Calculate expected profit scenarios
            pm_yes_cost = pm_contract.yes_price
            spread_cost = spread.net_cost
            spread_width = spread.short_leg.strike - spread.long_leg.strike
            
            # Scenario 1: Stock finishes above short strike (= threshold)
            # PM pays $1, spread pays full width (e.g., $1 if strikes are $499/$500)
            # This is the clean arbitrage case - both pay out
            above_scenario = Decimal(1) - pm_yes_cost + spread_width - spread_cost
            
            # Scenario 2: Stock finishes between strikes (long to short)
            # PM pays $0 (below threshold), spread pays (stock - long_strike)
            # For $499/$500 spread with stock at $499.50: spread pays $0.50, PM pays $0
            # This is a LOSS scenario (PM doesn't pay, only partial spread)
            mid_price = (spread.long_leg.strike + spread.short_leg.strike) / 2
            mid_scenario_spread_profit = mid_price - spread.long_leg.strike
            mid_scenario = -pm_yes_cost + mid_scenario_spread_profit - spread_cost
            
            # Scenario 3: Stock finishes below long strike
            # PM pays $0, spread expires worthless - total loss
            loss_scenario = -pm_yes_cost - spread_cost
            
            # Calculate expected profit
            # With tight spreads, the "between" scenario is small
            # Weight: 50% above, 30% mid (narrow range), 20% loss
            expected_profit = (
                Decimal("0.5") * above_scenario +
                Decimal("0.3") * mid_scenario +
                Decimal("0.2") * loss_scenario
            )
            
            # Compare against simply buying PM NO side (the alternative)
            # PM NO costs (1 - yes_price) and pays $1 if stock <= threshold
            pm_no_cost = Decimal(1) - pm_yes_cost
            pm_no_expected = (
                Decimal("0.2") * (Decimal(1) - pm_no_cost) +  # Stock < K-Δ: NO wins
                Decimal("0.3") * (Decimal(1) - pm_no_cost) +  # Stock K-Δ to K: NO wins
                Decimal("0.5") * (-pm_no_cost)  # Stock > K: NO loses
            )
            
            # Arbitrage exists if our combo beats the alternative
            relative_advantage = expected_profit - pm_no_expected
            
            # Check if opportunity meets criteria
            if expected_profit >= self.min_profit_threshold and relative_advantage > 0:
                # Calculate confidence based on liquidity, spread quality
                confidence = self._calculate_confidence(
                    pm_contract=pm_contract,
                    spread=spread,
                    expected_profit=expected_profit
                )
                
                if confidence >= self.min_confidence:
                    opportunity = ArbitrageOpportunity(
                        id=str(uuid.uuid4()),
                        timestamp=datetime.now(),
                        polymarket_contract=pm_contract,
                        options_spread=spread,
                        expected_profit=expected_profit,
                        confidence_score=confidence,
                        risk_metrics={
                            "above_short_profit": float(above_scenario),
                            "between_strikes_profit": float(mid_scenario),
                            "max_loss": float(loss_scenario),
                            "pm_yes_cost": float(pm_yes_cost),
                            "pm_no_cost": float(pm_no_cost),
                            "pm_no_expected": float(pm_no_expected),
                            "relative_advantage": float(relative_advantage),
                            "spread_cost": float(spread_cost),
                            "spread_width": float(spread_width),
                            "long_strike": float(spread.long_leg.strike),
                            "short_strike": float(spread.short_leg.strike),
                            "breakeven_stock_price": float(spread.breakeven)
                        }
                    )
                    opportunities.append(opportunity)
        
        logger.info(
            f"Found {len(opportunities)} call spread arbitrage opportunities "
            f"for {pm_contract.ticker}"
        )
        return opportunities
    
    def detect_put_spread_arbitrage(
        self,
        pm_contract: PolymarketContract,
        options: List[OptionsContract]
    ) -> List[ArbitrageOpportunity]:
        """
        Detect arbitrage using put spreads for "below threshold" events.
        
        Strategy:
        - Polymarket: Buy YES on "stock < threshold" (pays $1 if below)
        - Options: Buy put spread with long leg above threshold, short leg AT threshold
          - Long $(K+Δ) put, Short $K put where K = threshold
          - If stock < K: Spread pays Δ (max width), PM pays $1 → Both win
          - If stock between K and (K+Δ): Spread pays partial, PM pays $0 → Spread only
          - If stock > K+Δ: Both expire worthless
        
        Arbitrage exists when:
        - (Options spread + PM YES) expected payout > cost
        - AND this combination is MORE attractive than buying PM NO
        
        Args:
            pm_contract: Polymarket contract (condition="below")
            options: Options chain for underlying
            
        Returns:
            List of detected opportunities
        """
        if pm_contract.condition != "below":
            return []
        
        opportunities = []
        
        # Find optimal put spreads near threshold
        spreads = self.spread_builder.find_optimal_spreads(
            options=options,
            target_strike=pm_contract.threshold,
            spread_type="put_spread",
            max_width=pm_contract.threshold * Decimal("0.10")
        )
        
        for spread in spreads:
            pm_yes_cost = pm_contract.yes_price
            spread_cost = spread.net_cost
            spread_width = spread.long_leg.strike - spread.short_leg.strike
            
            # Scenario 1: Stock finishes below short strike (= threshold)
            # PM pays $1, spread pays full width (e.g., $1 if strikes are $501/$500)
            # This is the clean arbitrage case - both pay out
            below_scenario = Decimal(1) - pm_yes_cost + spread_width - spread_cost
            
            # Scenario 2: Stock finishes between strikes (short to long)
            # PM pays $0 (above threshold), spread pays (long_strike - stock)
            # For $501/$500 spread with stock at $500.50: spread pays $0.50, PM pays $0
            # This is a LOSS scenario (PM doesn't pay, only partial spread)
            mid_price = (spread.long_leg.strike + spread.short_leg.strike) / 2
            mid_scenario_spread_profit = spread.long_leg.strike - mid_price
            mid_scenario = -pm_yes_cost + mid_scenario_spread_profit - spread_cost
            
            # Scenario 3: Stock finishes above long strike
            # PM pays $0, spread expires worthless - total loss
            loss_scenario = -pm_yes_cost - spread_cost
            
            # Expected profit (same weights as call spread)
            expected_profit = (
                Decimal("0.5") * below_scenario +
                Decimal("0.3") * mid_scenario +
                Decimal("0.2") * loss_scenario
            )
            
            # Compare against simply buying PM NO side
            pm_no_cost = Decimal(1) - pm_yes_cost
            pm_no_expected = (
                Decimal("0.2") * (-pm_no_cost) +  # Stock > K+Δ: NO loses
                Decimal("0.3") * (-pm_no_cost) +  # Stock K to K+Δ: NO loses  
                Decimal("0.5") * (Decimal(1) - pm_no_cost)  # Stock < K: NO wins
            )
            
            relative_advantage = expected_profit - pm_no_expected
            
            if expected_profit >= self.min_profit_threshold and relative_advantage > 0:
                confidence = self._calculate_confidence(
                    pm_contract=pm_contract,
                    spread=spread,
                    expected_profit=expected_profit
                )
                
                if confidence >= self.min_confidence:
                    opportunity = ArbitrageOpportunity(
                        id=str(uuid.uuid4()),
                        timestamp=datetime.now(),
                        polymarket_contract=pm_contract,
                        options_spread=spread,
                        expected_profit=expected_profit,
                        confidence_score=confidence,
                        risk_metrics={
                            "below_short_profit": float(below_scenario),
                            "between_strikes_profit": float(mid_scenario),
                            "max_loss": float(loss_scenario),
                            "pm_yes_cost": float(pm_yes_cost),
                            "pm_no_cost": float(pm_no_cost),
                            "pm_no_expected": float(pm_no_expected),
                            "relative_advantage": float(relative_advantage),
                            "spread_cost": float(spread_cost),
                            "spread_width": float(spread_width),
                            "long_strike": float(spread.long_leg.strike),
                            "short_strike": float(spread.short_leg.strike),
                            "breakeven_stock_price": float(spread.breakeven)
                        }
                    )
                    opportunities.append(opportunity)
        
        logger.info(
            f"Found {len(opportunities)} put spread arbitrage opportunities "
            f"for {pm_contract.ticker}"
        )
        return opportunities
    
    def _calculate_confidence(
        self,
        pm_contract: PolymarketContract,
        spread: Spread,
        expected_profit: Decimal
    ) -> float:
        """
        Calculate confidence score for an opportunity.
        
        Factors:
        - Polymarket liquidity
        - Options liquidity (volume, open interest)
        - Bid-ask spread quality
        - Expected profit magnitude
        
        Returns:
            Confidence score (0-1)
        """
        score = 0.0
        
        # Liquidity score (0-0.3)
        pm_liquidity = pm_contract.yes_liquidity
        if pm_liquidity > 10000:
            score += 0.3
        elif pm_liquidity > 5000:
            score += 0.2
        elif pm_liquidity > 1000:
            score += 0.1
        
        # Options liquidity (0-0.3)
        total_volume = spread.long_leg.volume + spread.short_leg.volume
        total_oi = spread.long_leg.open_interest + spread.short_leg.open_interest
        if total_volume > 100 or total_oi > 500:
            score += 0.3
        elif total_volume > 50 or total_oi > 200:
            score += 0.2
        elif total_volume > 10 or total_oi > 50:
            score += 0.1
        
        # Spread quality (0-0.2)
        long_spread_pct = (spread.long_leg.ask - spread.long_leg.bid) / spread.long_leg.mid if spread.long_leg.mid > 0 else Decimal(1)
        short_spread_pct = (spread.short_leg.ask - spread.short_leg.bid) / spread.short_leg.mid if spread.short_leg.mid > 0 else Decimal(1)
        avg_spread = (long_spread_pct + short_spread_pct) / 2
        
        if avg_spread < Decimal("0.05"):  # 5% spread
            score += 0.2
        elif avg_spread < Decimal("0.10"):
            score += 0.1
        
        # Profit magnitude (0-0.2)
        if expected_profit > Decimal("0.20"):
            score += 0.2
        elif expected_profit > Decimal("0.10"):
            score += 0.15
        elif expected_profit > Decimal("0.05"):
            score += 0.1
        
        return min(score, 1.0)
    
    def detect_all_opportunities(
        self,
        pm_contracts: List[PolymarketContract],
        options_by_ticker: dict
    ) -> List[ArbitrageOpportunity]:
        """
        Detect all arbitrage opportunities across multiple contracts.
        
        Args:
            pm_contracts: List of Polymarket contracts
            options_by_ticker: Dict mapping ticker -> List[OptionsContract]
            
        Returns:
            List of all detected opportunities
        """
        all_opportunities = []
        
        for pm_contract in pm_contracts:
            ticker = pm_contract.ticker
            if not ticker or ticker not in options_by_ticker:
                continue
            
            options = options_by_ticker[ticker]
            
            if pm_contract.condition == "above":
                opps = self.detect_call_spread_arbitrage(pm_contract, options)
            elif pm_contract.condition == "below":
                opps = self.detect_put_spread_arbitrage(pm_contract, options)
            else:
                continue
            
            all_opportunities.extend(opps)
        
        # Sort by expected profit
        all_opportunities.sort(key=lambda o: o.expected_profit, reverse=True)
        
        logger.info(f"Total opportunities detected: {len(all_opportunities)}")
        return all_opportunities
