"""
Risk limits enforcement.
"""
from decimal import Decimal
from typing import Dict
import logging

logger = logging.getLogger("ArbLogic.RiskLimits")


class RiskLimitManager:
    """Enforce risk limits across the system"""
    
    def __init__(
        self,
        max_concurrent_positions: int = 5,
        max_daily_loss: Decimal = Decimal("500"),
        max_position_size: Decimal = Decimal("2500"),
        stop_loss_pct: Decimal = Decimal("0.15")
    ):
        """
        Initialize risk limit manager.
        
        Args:
            max_concurrent_positions: Max number of open positions
            max_daily_loss: Maximum acceptable daily loss
            max_position_size: Maximum size per position
            stop_loss_pct: Stop loss percentage
        """
        self.max_concurrent = max_concurrent_positions
        self.max_daily_loss = max_daily_loss
        self.max_position_size = max_position_size
        self.stop_loss_pct = stop_loss_pct
        
        # Track current state
        self.open_positions = 0
        self.daily_pnl = Decimal(0)
        self.positions = {}
    
    def can_open_position(self, position_size: Decimal) -> tuple[bool, str]:
        """
        Check if a new position can be opened.
        
        Returns:
            Tuple of (allowed, reason)
        """
        # Check concurrent positions
        if self.open_positions >= self.max_concurrent:
            return False, f"Max concurrent positions reached ({self.max_concurrent})"
        
        # Check daily loss limit
        if self.daily_pnl <= -self.max_daily_loss:
            return False, f"Daily loss limit exceeded (${-self.daily_pnl:.2f} / ${self.max_daily_loss:.2f})"
        
        # Check position size
        if position_size > self.max_position_size:
            return False, f"Position size ${position_size:.2f} exceeds limit ${self.max_position_size:.2f}"
        
        return True, "OK"
    
    def register_position(self, position_id: str, size: Decimal, entry_value: Decimal):
        """Register a new open position"""
        self.positions[position_id] = {
            "size": size,
            "entry_value": entry_value,
            "current_value": entry_value,
            "pnl": Decimal(0)
        }
        self.open_positions += 1
        logger.info(f"Position registered: {position_id}, size=${size:.2f}")
    
    def update_position(self, position_id: str, current_value: Decimal):
        """Update position value and check stop loss"""
        if position_id not in self.positions:
            logger.warning(f"Unknown position: {position_id}")
            return
        
        position = self.positions[position_id]
        old_pnl = position["pnl"]
        
        position["current_value"] = current_value
        position["pnl"] = current_value - position["entry_value"]
        
        # Update daily P&L
        pnl_change = position["pnl"] - old_pnl
        self.daily_pnl += pnl_change
        
        # Check stop loss
        loss_pct = position["pnl"] / position["entry_value"] if position["entry_value"] > 0 else Decimal(0)
        if loss_pct <= -self.stop_loss_pct:
            logger.warning(
                f"Stop loss triggered for {position_id}: "
                f"{loss_pct*100:.2f}% loss"
            )
            # In production, would trigger automatic close
    
    def close_position(self, position_id: str, final_value: Decimal):
        """Close a position"""
        if position_id not in self.positions:
            logger.warning(f"Unknown position: {position_id}")
            return
        
        position = self.positions[position_id]
        final_pnl = final_value - position["entry_value"]
        
        # Update daily P&L
        pnl_change = final_pnl - position["pnl"]
        self.daily_pnl += pnl_change
        
        del self.positions[position_id]
        self.open_positions -= 1
        
        logger.info(
            f"Position closed: {position_id}, "
            f"final P&L: ${final_pnl:.2f}"
        )
    
    def reset_daily_pnl(self):
        """Reset daily P&L (call at start of each trading day)"""
        logger.info(f"Resetting daily P&L: ${self.daily_pnl:.2f}")
        self.daily_pnl = Decimal(0)
    
    def get_risk_summary(self) -> Dict:
        """Get current risk metrics"""
        total_exposure = sum(p["entry_value"] for p in self.positions.values())
        total_pnl = sum(p["pnl"] for p in self.positions.values())
        
        return {
            "open_positions": self.open_positions,
            "max_concurrent": self.max_concurrent,
            "total_exposure": float(total_exposure),
            "total_pnl": float(total_pnl),
            "daily_pnl": float(self.daily_pnl),
            "max_daily_loss": float(self.max_daily_loss),
            "daily_loss_remaining": float(self.max_daily_loss + self.daily_pnl),
            "positions": {
                pid: {
                    "entry_value": float(p["entry_value"]),
                    "current_value": float(p["current_value"]),
                    "pnl": float(p["pnl"]),
                    "pnl_pct": float(p["pnl"] / p["entry_value"] * 100) if p["entry_value"] > 0 else 0
                }
                for pid, p in self.positions.items()
            }
        }
