"""
Options chain fetcher using multiple data sources.
Supports Alpaca, Polygon.io, and other providers.
"""
import asyncio
import aiohttp
from typing import List, Optional, Dict
from decimal import Decimal
from datetime import datetime, timedelta
import logging

from ..utils.models import OptionsContract

logger = logging.getLogger("ArbLogic.Options")


class OptionsChainFetcher:
    """Fetch options chain data"""
    
    def __init__(
        self,
        alpaca_key: Optional[str] = None,
        alpaca_secret: Optional[str] = None,
        polygon_key: Optional[str] = None,
        use_paper: bool = True
    ):
        self.alpaca_key = alpaca_key
        self.alpaca_secret = alpaca_secret
        self.polygon_key = polygon_key
        self.use_paper = use_paper
        
        # API endpoints
        if use_paper:
            self.alpaca_base = "https://paper-api.alpaca.markets"
        else:
            self.alpaca_base = "https://api.alpaca.markets"
            
        self.polygon_base = "https://api.polygon.io"
    
    def _get_alpaca_headers(self) -> dict:
        """Get headers for Alpaca API requests"""
        return {
            "APCA-API-KEY-ID": self.alpaca_key,
            "APCA-API-SECRET-KEY": self.alpaca_secret
        }
    
    async def fetch_options_chain_alpaca(
        self,
        underlying: str,
        expiration_date: datetime
    ) -> List[OptionsContract]:
        """
        Fetch options chain from Alpaca.
        
        Args:
            underlying: Ticker symbol
            expiration_date: Target expiration date
            
        Returns:
            List of OptionsContract objects
        """
        async with aiohttp.ClientSession() as session:
            # First, get option contracts
            url = f"{self.alpaca_base}/v2/options/contracts"
            params = {
                "underlying_symbols": underlying,
                "expiration_date": expiration_date.strftime("%Y-%m-%d")
            }
            
            async with session.get(
                url,
                headers=self._get_alpaca_headers(),
                params=params
            ) as response:
                if response.status != 200:
                    logger.error(f"Failed to fetch options contracts: {response.status}")
                    return []
                
                data = await response.json()
                contracts_data = data.get("option_contracts", [])
            
            # Now fetch quotes for each contract
            contracts = []
            for contract_data in contracts_data:
                symbol = contract_data.get("symbol")
                
                # Get latest quote
                quote_url = f"{self.alpaca_base}/v2/options/quotes/latest"
                quote_params = {"symbols": symbol}
                
                async with session.get(
                    quote_url,
                    headers=self._get_alpaca_headers(),
                    params=quote_params
                ) as quote_response:
                    if quote_response.status == 200:
                        quote_data = await quote_response.json()
                        quote = quote_data.get("quotes", {}).get(symbol, {})
                        
                        bid = Decimal(str(quote.get("bid_price", 0)))
                        ask = Decimal(str(quote.get("ask_price", 0)))
                        
                        contract = OptionsContract(
                            symbol=symbol,
                            underlying=underlying,
                            strike=Decimal(str(contract_data.get("strike_price"))),
                            expiration=datetime.fromisoformat(
                                contract_data.get("expiration_date")
                            ),
                            option_type=contract_data.get("type").lower(),
                            bid=bid,
                            ask=ask,
                            mid=(bid + ask) / 2 if bid > 0 and ask > 0 else Decimal(0),
                            volume=quote.get("volume", 0),
                            open_interest=contract_data.get("open_interest", 0),
                            implied_volatility=None  # Not always available
                        )
                        contracts.append(contract)
            
            logger.info(f"Fetched {len(contracts)} options for {underlying}")
            return contracts
    
    async def fetch_options_chain_polygon(
        self,
        underlying: str,
        expiration_date: datetime
    ) -> List[OptionsContract]:
        """
        Fetch options chain from Polygon.io (more comprehensive data).
        
        Args:
            underlying: Ticker symbol
            expiration_date: Target expiration date
            
        Returns:
            List of OptionsContract objects
        """
        if not self.polygon_key:
            logger.warning("Polygon API key not provided")
            return []
        
        async with aiohttp.ClientSession() as session:
            # Get options contracts
            exp_str = expiration_date.strftime("%Y-%m-%d")
            url = f"{self.polygon_base}/v3/reference/options/contracts"
            params = {
                "underlying_ticker": underlying,
                "expiration_date": exp_str,
                "apiKey": self.polygon_key,
                "limit": 1000
            }
            
            async with session.get(url, params=params) as response:
                if response.status != 200:
                    logger.error(f"Failed to fetch from Polygon: {response.status}")
                    return []
                
                data = await response.json()
                results = data.get("results", [])
            
            # Fetch quotes for contracts
            contracts = []
            for contract_data in results:
                ticker = contract_data.get("ticker")
                
                # Get snapshot with quote data
                snapshot_url = f"{self.polygon_base}/v3/snapshot/options/{underlying}/{ticker}"
                snapshot_params = {"apiKey": self.polygon_key}
                
                async with session.get(snapshot_url, params=snapshot_params) as snap_response:
                    if snap_response.status == 200:
                        snap_data = await snap_response.json()
                        result = snap_data.get("results", {})
                        last_quote = result.get("last_quote", {})
                        details = result.get("details", {})
                        
                        bid = Decimal(str(last_quote.get("bid", 0)))
                        ask = Decimal(str(last_quote.get("ask", 0)))
                        
                        contract = OptionsContract(
                            symbol=ticker,
                            underlying=underlying,
                            strike=Decimal(str(details.get("strike_price", 0))),
                            expiration=datetime.fromisoformat(
                                details.get("expiration_date", "")
                            ),
                            option_type=details.get("contract_type", "").lower(),
                            bid=bid,
                            ask=ask,
                            mid=(bid + ask) / 2 if bid > 0 and ask > 0 else Decimal(0),
                            volume=result.get("day", {}).get("volume", 0),
                            open_interest=details.get("open_interest", 0),
                            implied_volatility=result.get("implied_volatility")
                        )
                        contracts.append(contract)
                
                # Rate limiting
                await asyncio.sleep(0.1)
            
            logger.info(f"Fetched {len(contracts)} options from Polygon for {underlying}")
            return contracts
    
    async def get_tomorrow_options_chain(
        self,
        underlying: str,
        source: str = "alpaca"
    ) -> List[OptionsContract]:
        """
        Get options chain expiring tomorrow.
        
        Args:
            underlying: Ticker symbol
            source: Data source ("alpaca" or "polygon")
            
        Returns:
            List of OptionsContract objects
        """
        tomorrow = datetime.now() + timedelta(days=1)
        
        if source == "alpaca":
            return await self.fetch_options_chain_alpaca(underlying, tomorrow)
        elif source == "polygon":
            return await self.fetch_options_chain_polygon(underlying, tomorrow)
        else:
            raise ValueError(f"Unknown source: {source}")
    
    def filter_near_strikes(
        self,
        contracts: List[OptionsContract],
        reference_price: Decimal,
        max_distance_pct: float = 0.05
    ) -> List[OptionsContract]:
        """
        Filter options to strikes near a reference price.
        
        Args:
            contracts: List of all options
            reference_price: Target price (e.g., Polymarket threshold)
            max_distance_pct: Maximum distance as % of reference price
            
        Returns:
            Filtered list of contracts
        """
        max_distance = reference_price * Decimal(str(max_distance_pct))
        
        filtered = [
            c for c in contracts
            if abs(c.strike - reference_price) <= max_distance
        ]
        
        logger.info(
            f"Filtered to {len(filtered)} options near ${reference_price} "
            f"(±{max_distance_pct*100}%)"
        )
        return filtered


# Example usage
async def main():
    fetcher = OptionsChainFetcher(
        alpaca_key="YOUR_KEY",
        alpaca_secret="YOUR_SECRET",
        use_paper=True
    )
    
    contracts = await fetcher.get_tomorrow_options_chain("SPY", source="alpaca")
    
    # Filter to strikes near $500
    near_500 = fetcher.filter_near_strikes(contracts, Decimal("500"), max_distance_pct=0.02)
    
    for contract in near_500[:10]:
        print(f"\n{contract.symbol}")
        print(f"Strike: ${contract.strike}")
        print(f"Type: {contract.option_type}")
        print(f"Bid/Ask: ${contract.bid} / ${contract.ask}")


if __name__ == "__main__":
    asyncio.run(main())
