"""
Alpaca options execution module (paper and live trading).
"""
import asyncio
import aiohttp
from typing import Dict, List, Optional
from decimal import Decimal
from datetime import datetime
import logging

from ..utils.models import Spread, ExecutionResult

logger = logging.getLogger("ArbLogic.AlpacaExecution")


class AlpacaExecutor:
    """Execute options orders via Alpaca"""
    
    def __init__(
        self,
        api_key: str,
        api_secret: str,
        use_paper: bool = True
    ):
        """
        Initialize Alpaca executor.
        
        Args:
            api_key: Alpaca API key
            api_secret: Alpaca API secret
            use_paper: Use paper trading (True) or live (False)
        """
        self.api_key = api_key
        self.api_secret = api_secret
        self.use_paper = use_paper
        
        if use_paper:
            self.base_url = "https://paper-api.alpaca.markets"
        else:
            self.base_url = "https://api.alpaca.markets"
        
        self.pending_orders = {}
    
    def _get_headers(self) -> Dict:
        """Get authentication headers"""
        return {
            "APCA-API-KEY-ID": self.api_key,
            "APCA-API-SECRET-KEY": self.api_secret,
            "Content-Type": "application/json"
        }
    
    async def place_option_order(
        self,
        symbol: str,
        qty: int,
        side: str,
        order_type: str = "limit",
        limit_price: Optional[Decimal] = None,
        time_in_force: str = "day"
    ) -> Dict:
        """
        Place an options order.
        
        Args:
            symbol: Options symbol (OCC format)
            qty: Number of contracts
            side: "buy" or "sell"
            order_type: "limit", "market", etc.
            limit_price: Limit price for limit orders
            time_in_force: "day", "gtc", "ioc", etc.
            
        Returns:
            Order response
        """
        async with aiohttp.ClientSession() as session:
            url = f"{self.base_url}/v2/orders"
            
            payload = {
                "symbol": symbol,
                "qty": qty,
                "side": side,
                "type": order_type,
                "time_in_force": time_in_force,
                "order_class": "simple"
            }
            
            if order_type == "limit" and limit_price:
                payload["limit_price"] = str(limit_price)
            
            logger.info(
                f"Placing {side} {order_type} order: {qty} {symbol} "
                f"@ ${limit_price if limit_price else 'market'}"
            )
            
            async with session.post(
                url,
                headers=self._get_headers(),
                json=payload
            ) as response:
                if response.status in [200, 201]:
                    order_data = await response.json()
                    order_id = order_data.get("id")
                    self.pending_orders[order_id] = order_data
                    logger.info(f"Order placed: {order_id}")
                    return order_data
                else:
                    error = await response.text()
                    logger.error(f"Order failed: {response.status} - {error}")
                    raise Exception(f"Order placement failed: {error}")
    
    async def place_spread_order(
        self,
        long_leg_symbol: str,
        short_leg_symbol: str,
        qty: int,
        spread_type: str,
        net_debit_limit: Optional[Decimal] = None
    ) -> Dict:
        """
        Place a spread order (both legs simultaneously).
        
        Args:
            long_leg_symbol: Symbol for long leg
            short_leg_symbol: Symbol for short leg
            qty: Number of spreads
            spread_type: "call_spread" or "put_spread"
            net_debit_limit: Maximum net debit to pay
            
        Returns:
            Combined order result
        """
        # Alpaca doesn't have native spread orders, so we'll use bracket/OTO
        # Or place legs separately with monitoring
        
        logger.info(f"Placing {spread_type}: {qty} contracts")
        
        try:
            # Place long leg first (buy)
            long_order = await self.place_option_order(
                symbol=long_leg_symbol,
                qty=qty,
                side="buy",
                order_type="limit" if net_debit_limit else "market",
                limit_price=net_debit_limit if net_debit_limit else None
            )
            
            # Wait briefly for fill
            await asyncio.sleep(1)
            long_status = await self.get_order_status(long_order["id"])
            
            if long_status.get("status") != "filled":
                logger.warning("Long leg not filled immediately")
                # Could implement retry logic here
            
            # Place short leg (sell)
            short_order = await self.place_option_order(
                symbol=short_leg_symbol,
                qty=qty,
                side="sell",
                order_type="limit" if net_debit_limit else "market"
            )
            
            await asyncio.sleep(1)
            short_status = await self.get_order_status(short_order["id"])
            
            return {
                "spread_type": spread_type,
                "long_leg": long_status,
                "short_leg": short_status,
                "status": "success" if (
                    long_status.get("status") == "filled" and 
                    short_status.get("status") == "filled"
                ) else "partial"
            }
            
        except Exception as e:
            logger.error(f"Spread order failed: {e}")
            raise
    
    async def get_order_status(self, order_id: str) -> Dict:
        """
        Get status of an order.
        
        Args:
            order_id: Alpaca order ID
            
        Returns:
            Order status data
        """
        async with aiohttp.ClientSession() as session:
            url = f"{self.base_url}/v2/orders/{order_id}"
            
            async with session.get(url, headers=self._get_headers()) as response:
                if response.status == 200:
                    return await response.json()
                else:
                    logger.error(f"Failed to get order status: {response.status}")
                    return {"status": "unknown"}
    
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel an order"""
        async with aiohttp.ClientSession() as session:
            url = f"{self.base_url}/v2/orders/{order_id}"
            
            async with session.delete(url, headers=self._get_headers()) as response:
                success = response.status == 200
                if success:
                    logger.info(f"Cancelled order {order_id}")
                    if order_id in self.pending_orders:
                        del self.pending_orders[order_id]
                return success
    
    async def execute_spread(
        self,
        spread: Spread,
        qty: int,
        max_net_debit: Optional[Decimal] = None
    ) -> ExecutionResult:
        """
        Execute an options spread.
        
        Args:
            spread: Spread to execute
            qty: Number of spread contracts
            max_net_debit: Maximum net debit to pay
            
        Returns:
            ExecutionResult
        """
        start_time = datetime.now()
        
        try:
            result = await self.place_spread_order(
                long_leg_symbol=spread.long_leg.symbol,
                short_leg_symbol=spread.short_leg.symbol,
                qty=qty,
                spread_type=spread.spread_type,
                net_debit_limit=max_net_debit
            )
            
            if result["status"] == "success":
                # Calculate actual fill prices
                long_fill = Decimal(result["long_leg"].get("filled_avg_price", 0))
                short_fill = Decimal(result["short_leg"].get("filled_avg_price", 0))
                net_debit = long_fill - short_fill
                
                # Calculate slippage vs expected
                expected_debit = spread.net_cost
                slippage = (net_debit - expected_debit) * qty * 100
                
                total_cost = net_debit * qty * 100  # 100 shares per contract
                
                return ExecutionResult(
                    opportunity_id="",
                    polymarket_filled=False,
                    options_filled=True,
                    options_fill_prices={
                        "long": float(long_fill),
                        "short": float(short_fill),
                        "net_debit": float(net_debit)
                    },
                    total_cost=total_cost,
                    execution_time=datetime.now(),
                    slippage=slippage,
                    status="success"
                )
            else:
                return ExecutionResult(
                    opportunity_id="",
                    polymarket_filled=False,
                    options_filled=False,
                    total_cost=Decimal(0),
                    execution_time=datetime.now(),
                    slippage=Decimal(0),
                    status="partial"
                )
                
        except Exception as e:
            logger.error(f"Spread execution failed: {e}")
            return ExecutionResult(
                opportunity_id="",
                polymarket_filled=False,
                options_filled=False,
                total_cost=Decimal(0),
                execution_time=datetime.now(),
                slippage=Decimal(0),
                status="failed"
            )
    
    async def get_account_info(self) -> Dict:
        """Get account information"""
        async with aiohttp.ClientSession() as session:
            url = f"{self.base_url}/v2/account"
            
            async with session.get(url, headers=self._get_headers()) as response:
                if response.status == 200:
                    return await response.json()
                else:
                    logger.error(f"Failed to get account info: {response.status}")
                    return {}
    
    async def get_positions(self) -> List[Dict]:
        """Get current positions"""
        async with aiohttp.ClientSession() as session:
            url = f"{self.base_url}/v2/positions"
            
            async with session.get(url, headers=self._get_headers()) as response:
                if response.status == 200:
                    return await response.json()
                else:
                    logger.error(f"Failed to get positions: {response.status}")
                    return []


# Example usage
async def main():
    executor = AlpacaExecutor(
        api_key="YOUR_KEY",
        api_secret="YOUR_SECRET",
        use_paper=True
    )
    
    # Get account info
    account = await executor.get_account_info()
    print(f"Account equity: ${account.get('equity', 0)}")
    
    # Get positions
    positions = await executor.get_positions()
    print(f"Open positions: {len(positions)}")


if __name__ == "__main__":
    asyncio.run(main())
