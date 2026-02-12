# Polymarket-Options Arbitrage System

## Our Shared Understanding

This system detects and executes arbitrage opportunities between Polymarket prediction markets and traditional options markets. The core insight: use options spreads as a proxy for price movement, combining them with Polymarket positions to beat simply taking the opposite side of the Polymarket bet.

## The Core Arbitrage Strategy

### Example: "Will SPY close above $500 tomorrow?"

**Polymarket Market:**
- YES: $0.60 (pays $1 if SPY > $500)
- NO: $0.40 (pays $1 if SPY ≤ $500)

**Our Strategy: Options Spread + PM YES**
- Buy PM YES for $0.60
- Buy $499/$500 call spread for $0.70
- Total cost: $1.30

**Why This Configuration?**
The spread has:
- **Long leg**: $499 call (one strike BELOW threshold)
- **Short leg**: $500 call (AT the threshold)

This creates a binary-like payoff where:
- **SPY > $500**: Spread pays $1, PM pays $1 → Total $2.00 - $1.30 = **$0.70 profit** ✅
- **SPY $499-$500**: Spread pays ~$0.50, PM pays $0 → Loss (but narrow range)
- **SPY < $499**: Both worthless → **-$1.30 loss** ❌

**The Arbitrage Check:**
We compare against simply buying PM NO:
- PM NO costs $0.40
- Expected return of (Spread + PM YES) must beat expected return of PM NO
- Only flag opportunities where `relative_advantage > 0`

The options spread acts as a proxy for the price movement, augmenting the PM position to create better risk-adjusted returns than just betting on the opposite outcome.

## Complete Workflow (Chronological)

### 1. **Configuration** (`config/settings.yaml`)
- API keys (Polymarket, Alpaca, Polygon)
- Risk limits (max capital, position size, daily loss limits)
- Detection thresholds (min profit, confidence scores)
- Monitored tickers

### 2. **Data Models** (`src/utils/models.py`)
Foundation data structures:
- `PolymarketContract`: YES/NO prices, liquidity, threshold, ticker
- `OptionsContract`: Strike, bid/ask, volume, open interest
- `Spread`: Long/short legs, net cost, max profit/loss
- `ArbitrageOpportunity`: Combined opportunity with confidence score
- `SimulationResult`: P&L projections with slippage
- `ExecutionResult`: Actual fill prices and outcomes

### 3. **Data Collection** (`src/data_fetchers/`)

**Polymarket Fetcher** (`polymarket.py`):
- Scans for binary outcome markets expiring tomorrow
- Filters for threshold events: "Stock > $X" or "Stock < $X"
- Extracts YES/NO prices, liquidity depth
- Parses threshold and ticker from question text

**Options Chain Fetcher** (`options_chain.py`):
- Pulls options expiring tomorrow via Alpaca API
- Gets all calls/puts for monitored tickers
- Filters to strikes near Polymarket threshold (±5%)
- Captures bid/ask, volume, open interest

### 4. **Arbitrage Detection** (`src/arbitrage/`)

**Spread Builder** (`spreads.py`):
- Constructs spreads with short leg AT threshold
- Long leg one strike away (below for calls, above for puts)
- Sorts by tightest width (most binary-like payoff)
- Max width: 2% of threshold by default

**Arbitrage Detector** (`detector.py`):
Core detection logic:

For **"Stock > Threshold"** (call spreads):
```python
# Long $(K-Δ) call, Short $K call (K = threshold)
# If stock > K: Both spread and PM pay out
# Compare against just buying PM NO

Scenarios:
1. Stock > K: Spread pays Δ, PM pays $1 (win on both)
2. Stock (K-Δ) to K: Spread pays partial, PM pays $0 (risky)
3. Stock < K-Δ: Both worthless (max loss)

Arbitrage if: (Spread + PM YES) expected > PM NO expected
```

For **"Stock < Threshold"** (put spreads):
```python
# Long $(K+Δ) put, Short $K put (K = threshold)
# If stock < K: Both spread and PM pay out
# Same comparison logic
```

**Key Insight**: We're not just looking for positive expected profit. We're checking if combining the spread with PM YES beats the alternative of simply buying PM NO. The spread must add value beyond just inverting the bet.

### 5. **Simulation** (`src/simulation/`)

**Slippage Models** (`slippage.py`):

*Polymarket*:
- 2% trading fee + ~$5 gas
- Price impact: `(order_size / liquidity)^1.5 * price * 0.1`
- Non-linear: larger orders = exponentially worse slippage

*Options*:
- Pay ~50% of bid-ask spread
- $0.65 commission per contract
- Liquidity penalty if order > 10% of daily volume

*Market Making Placeholder*:
- Future: capture spread by providing liquidity
- Hedge inventory risk with options

**Cost Calculator** (`costs.py`):
- Polymarket: fees, gas, total notional
- Options: commissions, regulatory fees, net debit
- Combined: total capital required, fee percentage

**Position Sizer** (`costs.py`):
Kelly Criterion constrained by:
- Max 25% of capital per trade
- Max 20% of PM liquidity
- Max 10% of options daily volume
- Risk limits (max loss per position)

**Scenario Simulator** (`scenarios.py`):
- Runs 5 price scenarios (way below, below, at, between, above)
- Calculates P&L for each with realistic slippage
- Computes expected, worst, and best case
- Recommends position size

### 6. **Risk Management** (`src/risk/`)

**Risk Limits** (`limits.py`):
- Max 5 concurrent positions
- Max $500 daily loss (stops trading if hit)
- 15% stop loss per position
- Tracks open positions and daily P&L

**Position Sizer** (`position_sizer.py`):
- Implements Kelly Criterion
- Applies capital and liquidity constraints
- Ensures minimum profit requirements

### 7. **Execution** (`src/execution/`)

**Two-Leg Execution Strategy** (`coordinator.py`):

**Step 1**: Execute options spread FIRST (faster, more liquid)
- Place both legs simultaneously
- Wait up to 30s for fill
- If fails → abort entirely (no PM position)

**Step 2**: Execute Polymarket position (only if options filled)
- Place limit order at max acceptable price
- Wait up to 30s for fill
- If fails → attempt to unwind options

This sequence minimizes leg risk (being stuck with only one side).

**Polymarket Executor** (`polymarket_exec.py`):
- Connects to Polymarket CLOB API
- Signs orders with Ethereum private key
- Monitors fills and calculates slippage

**Alpaca Executor** (`alpaca_exec.py`):
- Paper or live trading via Alpaca API
- Places spread orders (both legs)
- Tracks positions and P&L

### 8. **Monitoring** (`src/monitoring/`)

**Performance Tracking** (`logger.py`):
- Opportunities detected vs executed
- Success rate, total P&L
- Slippage analysis
- Average execution time
- Saves to JSON for analysis

**Alerts** (`logger.py`):
- Risk limit breaches
- Execution failures
- Stop loss triggers
- System errors

### 9. **Main Orchestration** (`main.py`)

The main loop ties everything together:
```python
while True:
    1. Fetch Polymarket contracts (tomorrow expiration)
    2. Fetch options chains for matching tickers
    3. Detect arbitrage opportunities
    4. Simulate with slippage models
    5. Check risk limits
    6. Execute viable opportunities
    7. Monitor and log performance
    8. Wait 60s, repeat
```

## Key Design Decisions

### Why $499/$500 instead of $500/$501?
With short leg at threshold ($500):
- When stock > $500: Both PM and spread pay out (aligned win)
- Spread width matches PM payout structure
- "Between strikes" zone ($499-$500) is where we're exposed, but minimal with tight width

### Why Compare to PM NO?
The arbitrage isn't just "can we make money?" but "can we make MORE than the alternative?"
- PM NO is always available as a simpler strategy
- If our combo doesn't beat it, why take the complexity?
- Ensures the spread truly adds value

### Why Execute Options First?
- Options markets are faster and more liquid
- If options don't fill, we avoid Polymarket entirely
- Minimizes leg risk (stuck with one side only)
- Easier to unwind options than Polymarket

## Project Structure

```
PolyOptionsArb/
├── config/
│   └── settings.yaml          # All configuration parameters
├── src/
│   ├── utils/                 # Foundation: models, helpers
│   ├── data_fetchers/         # Data collection: PM & options
│   ├── arbitrage/             # Detection: spreads & arbitrage logic
│   ├── simulation/            # Analysis: slippage & scenarios
│   ├── risk/                  # Risk: limits & position sizing
│   ├── execution/             # Execution: PM & Alpaca executors
│   └── monitoring/            # Monitoring: logging & performance
├── main.py                    # Main orchestration loop
├── requirements.txt           # Python dependencies
├── tests/                     # Unit tests
└── README.md                  # This file
```

## Getting Started

### 1. Install Dependencies
```bash
cd PolyOptionsArb
pip install -r requirements.txt
```

### 2. Configure API Keys
Edit `config/settings.yaml`:
```yaml
polymarket:
  api_key: "YOUR_KEY"
  private_key: "YOUR_ETH_PRIVATE_KEY"

alpaca:
  api_key: "YOUR_KEY"
  api_secret: "YOUR_SECRET"
  use_paper: true  # Start with paper trading!
```

### 3. Run in Dry-Run Mode
```bash
python main.py
```

The system will:
- ✅ Scan for opportunities
- ✅ Detect arbitrage
- ✅ Simulate execution
- ✅ Print results
- ❌ NOT place real orders (dry_run=True)

### 4. Enable Live Trading
In `main.py`, change:
```python
coordinator = ExecutionCoordinator(
    pm_executor=pm_executor,
    alpaca_executor=alpaca_executor,
    dry_run=False  # Enable real trading
)
```

## Key Parameters to Tune

### Detection (`config/settings.yaml`)
```yaml
detection:
  min_profit_threshold: 0.05  # Min $0.05 profit
  min_confidence: 0.7         # 70% confidence score
  max_spread_width_pct: 0.02  # Max 2% width for binary-like payoff
```

### Risk Management
```yaml
risk:
  max_concurrent_positions: 5
  max_daily_loss: 500         # Stop at $500 loss
  stop_loss_pct: 0.15         # 15% stop loss
```

### Position Sizing
```yaml
trading:
  max_capital: 10000
  max_position_pct: 0.25      # Max 25% per trade
```

## Risk Warnings

⚠️ **This is sophisticated financial automation:**

1. **Model Risk**: Slippage models may not match reality
2. **Execution Risk**: One leg may fill without the other
3. **Market Risk**: Prices can gap overnight
4. **Liquidity Risk**: Markets can dry up during volatility
5. **Regulatory Risk**: Ensure compliance in your jurisdiction

**Start with paper trading and small positions!**

## Next Steps

1. ✅ Review code and understand workflow
2. ✅ Configure API keys in settings.yaml
3. ✅ Run in dry-run mode
4. ✅ Monitor logs and tune parameters
5. ✅ Enable Alpaca paper trading
6. ✅ Monitor for 1+ weeks
7. ✅ Backtest with historical data
8. ✅ Start small live test (1-2 contracts)
9. ✅ Scale gradually

## Understanding the Math

### Expected Value Calculation
```
Strategy A (Spread + PM YES):
E[A] = P(>K) × (spread_width + 1 - total_cost) +
       P(K-Δ to K) × (partial_spread - total_cost) +
       P(<K-Δ) × (-total_cost)

Strategy B (PM NO only):
E[B] = P(>K) × (-no_cost) +
       P(≤K) × (1 - no_cost)

Arbitrage when: E[A] > E[B]
```

### Position Sizing (Kelly Criterion)
```
f* = (p × b - q) / b

Where:
- f* = fraction of capital to bet
- p = probability of winning
- q = probability of losing (1-p)
- b = odds (profit/loss ratio)

Constrained by liquidity and risk limits
```

## License
MIT - Use at your own risk

---

**Remember**: This README reflects our shared understanding of the project. The code implements this logic exactly as described. The key insight is using options spreads as a proxy for price movement, beating the alternative of simply taking the opposite PM position.
