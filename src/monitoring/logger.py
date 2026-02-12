"""
Simple logging and monitoring utilities.
"""
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime
from typing import Dict, List
import json
from decimal import Decimal


class JSONEncoder(json.JSONEncoder):
    """Custom JSON encoder for Decimal and datetime"""
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)
        if isinstance(obj, datetime):
            return obj.isoformat()
        return super().default(obj)


def setup_logger(
    name: str,
    log_file: str,
    level: str = "INFO",
    max_bytes: int = 100_000_000,  # 100MB
    backup_count: int = 5
) -> logging.Logger:
    """
    Set up a rotating file logger.
    
    Args:
        name: Logger name
        log_file: Path to log file
        level: Logging level
        max_bytes: Max size before rotation
        backup_count: Number of backup files
        
    Returns:
        Configured logger
    """
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, level.upper()))
    
    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    console_handler.setFormatter(console_formatter)
    
    # File handler with rotation
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=max_bytes,
        backupCount=backup_count
    )
    file_handler.setLevel(getattr(logging, level.upper()))
    file_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s'
    )
    file_handler.setFormatter(file_formatter)
    
    logger.addHandler(console_handler)
    logger.addHandler(file_handler)
    
    return logger


class PerformanceMonitor:
    """Track and monitor system performance"""
    
    def __init__(self):
        self.metrics = {
            "opportunities_detected": 0,
            "opportunities_executed": 0,
            "successful_executions": 0,
            "failed_executions": 0,
            "total_pnl": Decimal(0),
            "total_slippage": Decimal(0),
            "total_fees": Decimal(0),
            "execution_times": []
        }
        self.start_time = datetime.now()
    
    def record_opportunity(self):
        """Record a detected opportunity"""
        self.metrics["opportunities_detected"] += 1
    
    def record_execution(
        self,
        success: bool,
        pnl: Decimal,
        slippage: Decimal,
        fees: Decimal,
        execution_time_seconds: float
    ):
        """Record an execution result"""
        self.metrics["opportunities_executed"] += 1
        
        if success:
            self.metrics["successful_executions"] += 1
        else:
            self.metrics["failed_executions"] += 1
        
        self.metrics["total_pnl"] += pnl
        self.metrics["total_slippage"] += slippage
        self.metrics["total_fees"] += fees
        self.metrics["execution_times"].append(execution_time_seconds)
    
    def get_summary(self) -> Dict:
        """Get performance summary"""
        runtime = (datetime.now() - self.start_time).total_seconds()
        
        avg_execution_time = (
            sum(self.metrics["execution_times"]) / len(self.metrics["execution_times"])
            if self.metrics["execution_times"] else 0
        )
        
        success_rate = (
            self.metrics["successful_executions"] / self.metrics["opportunities_executed"]
            if self.metrics["opportunities_executed"] > 0 else 0
        )
        
        return {
            "runtime_seconds": runtime,
            "opportunities_detected": self.metrics["opportunities_detected"],
            "opportunities_executed": self.metrics["opportunities_executed"],
            "successful_executions": self.metrics["successful_executions"],
            "failed_executions": self.metrics["failed_executions"],
            "success_rate": success_rate,
            "total_pnl": float(self.metrics["total_pnl"]),
            "total_slippage": float(self.metrics["total_slippage"]),
            "total_fees": float(self.metrics["total_fees"]),
            "avg_execution_time": avg_execution_time,
            "net_profit": float(self.metrics["total_pnl"] - self.metrics["total_fees"])
        }
    
    def print_summary(self):
        """Print formatted summary"""
        summary = self.get_summary()
        
        print("\n" + "="*50)
        print("PERFORMANCE SUMMARY")
        print("="*50)
        print(f"Runtime: {summary['runtime_seconds']:.1f}s")
        print(f"Opportunities Detected: {summary['opportunities_detected']}")
        print(f"Opportunities Executed: {summary['opportunities_executed']}")
        print(f"Success Rate: {summary['success_rate']*100:.1f}%")
        print(f"\nP&L Breakdown:")
        print(f"  Gross P&L: ${summary['total_pnl']:.2f}")
        print(f"  Total Fees: ${summary['total_fees']:.2f}")
        print(f"  Total Slippage: ${summary['total_slippage']:.2f}")
        print(f"  Net Profit: ${summary['net_profit']:.2f}")
        print(f"\nAvg Execution Time: {summary['avg_execution_time']:.2f}s")
        print("="*50 + "\n")
    
    def save_to_file(self, filepath: str):
        """Save metrics to JSON file"""
        summary = self.get_summary()
        with open(filepath, 'w') as f:
            json.dump(summary, f, indent=2, cls=JSONEncoder)


class AlertManager:
    """Manage alerts for important events"""
    
    def __init__(self, log_file: str = "data/logs/alerts.log"):
        self.logger = setup_logger("Alerts", log_file, level="WARNING")
        self.alerts = []
    
    def alert(self, level: str, message: str, context: Dict = None):
        """
        Send an alert.
        
        Args:
            level: "INFO", "WARNING", "ERROR", "CRITICAL"
            message: Alert message
            context: Additional context data
        """
        alert_data = {
            "timestamp": datetime.now().isoformat(),
            "level": level,
            "message": message,
            "context": context or {}
        }
        
        self.alerts.append(alert_data)
        
        # Log the alert
        log_method = getattr(self.logger, level.lower(), self.logger.info)
        log_method(f"{message} | Context: {json.dumps(context, cls=JSONEncoder)}")
        
        # In production, could also send to:
        # - Slack/Discord webhook
        # - Email
        # - SMS
        # - PagerDuty
    
    def get_recent_alerts(self, count: int = 10) -> List[Dict]:
        """Get most recent alerts"""
        return self.alerts[-count:]
