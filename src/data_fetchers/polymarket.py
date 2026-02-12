"""
Polymarket API client for fetching contract data.
"""
import asyncio
import aiohttp
from typing import List, Optional
from decimal import Decimal
from datetime import datetime
import logging

from ..utils.models import PolymarketContract

logger = logging.getLogger("ArbLogic.Polymarket")


class PolymarketFetcher:
    """Fetch contract data from Polymarket"""
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key
        self.base_url = "https://clob.polymarket.com"
        self.gamma_url = "https://gamma-api.polymarket.com"
        
    async def fetch_markets(
        self,
        search_term: Optional[str] = None,
        closed: bool = False
    ) -> List[dict]:
        """
        Fetch markets from Polymarket.
        
        Args:
            search_term: Search string to filter markets
            closed: Include closed markets
            
        Returns:
            List of market data dictionaries
        """
        async with aiohttp.ClientSession() as session:
            url = f"{self.gamma_url}/markets"
            params = {"closed": str(closed).lower()}
            if search_term:
                params["search"] = search_term
                
            async with session.get(url, params=params) as response:
                if response.status == 200:
                    data = await response.json()
                    logger.info(f"Fetched {len(data)} markets from Polymarket")
                    return data
                else:
                    logger.error(f"Failed to fetch markets: {response.status}")
                    return []
    
    async def fetch_orderbook(self, token_id: str) -> dict:
        """
        Fetch order book for a specific token.
        
        Args:
            token_id: Token ID for the market outcome
            
        Returns:
            Order book data with bids and asks
        """
        async with aiohttp.ClientSession() as session:
            url = f"{self.base_url}/book"
            params = {"token_id": token_id}
            
            async with session.get(url, params=params) as response:
                if response.status == 200:
                    return await response.json()
                else:
                    logger.error(f"Failed to fetch orderbook: {response.status}")
                    return {"bids": [], "asks": []}
    
    def parse_threshold_market(self, market_data: dict) -> Optional[PolymarketContract]:
        """
        Parse market data and extract threshold information.
        
        Looks for markets like "Will STOCK close above $100 on DATE?"
        
        Args:
            market_data: Raw market data from API
            
        Returns:
            PolymarketContract if it's a threshold market, None otherwise
        """
        question = market_data.get("question", "")
        
        # Simple parsing - in production, use more robust NLP
        # Look for patterns like "above $X" or "below $X"
        threshold = None
        condition = None
        ticker = None
        
        # Extract threshold price
        if "above $" in question.lower():
            condition = "above"
            # Extract number after "above $"
            parts = question.lower().split("above $")
            if len(parts) > 1:
                price_str = parts[1].split()[0].replace(",", "")
                try:
                    threshold = Decimal(price_str)
                except:
                    pass
        elif "below $" in question.lower():
            condition = "below"
            parts = question.lower().split("below $")
            if len(parts) > 1:
                price_str = parts[1].split()[0].replace(",", "")
                try:
                    threshold = Decimal(price_str)
                except:
                    pass
        
        if threshold is None or condition is None:
            return None
        
        # Extract ticker (simplified - improve in production)
        # Look for common ticker patterns in question
        words = question.upper().split()
        for word in words:
            if len(word) <= 5 and word.isalpha():
                ticker = word
                break
        
        try:
            return PolymarketContract(
                contract_id=market_data.get("id", ""),
                question=question,
                end_date=datetime.fromisoformat(
                    market_data.get("end_date_iso", "").replace("Z", "+00:00")
                ),
                yes_price=Decimal(str(market_data.get("outcome_prices", [0.5])[0])),
                no_price=Decimal(str(1 - market_data.get("outcome_prices", [0.5])[0])),
                yes_liquidity=Decimal(str(market_data.get("liquidity", 0))),
                no_liquidity=Decimal(str(market_data.get("liquidity", 0))),
                threshold=threshold,
                ticker=ticker,
                condition=condition
            )
        except Exception as e:
            logger.error(f"Failed to parse market: {e}")
            return None
    
    async def get_tomorrow_threshold_markets(
        self,
        tickers: Optional[List[str]] = None
    ) -> List[PolymarketContract]:
        """
        Get all threshold markets expiring tomorrow.
        
        Args:
            tickers: Optional list of tickers to filter by
            
        Returns:
            List of PolymarketContract objects
        """
        markets = await self.fetch_markets(closed=False)
        
        contracts = []
        for market in markets:
            contract = self.parse_threshold_market(market)
            if contract:
                # Check if expires tomorrow
                tomorrow = datetime.now().date() + timedelta(days=1)
                if contract.end_date.date() == tomorrow:
                    # Filter by ticker if specified
                    if tickers is None or contract.ticker in tickers:
                        contracts.append(contract)
        
        logger.info(f"Found {len(contracts)} threshold markets expiring tomorrow")
        return contracts


# Example usage
async def main():
    fetcher = PolymarketFetcher()
    contracts = await fetcher.get_tomorrow_threshold_markets(tickers=["SPY", "AAPL"])
    
    for contract in contracts:
        print(f"\nContract: {contract.question}")
        print(f"Ticker: {contract.ticker}")
        print(f"Threshold: ${contract.threshold} ({contract.condition})")
        print(f"YES price: {contract.yes_price}")
        print(f"NO price: {contract.no_price}")


if __name__ == "__main__":
    from datetime import timedelta
    asyncio.run(main())
