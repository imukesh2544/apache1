# ⚡ StratEdge Pro
### Institutional-Grade Trading Strategy Research & Backtesting Platform

---

## 🚀 Quick Start

```bash
git clone <your-repo>
cd stratedge-pro
bash install.sh
```

Open http://localhost:3000 — that's it.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         StratEdge Pro                           │
├────────────────┬────────────────────────────┬───────────────────┤
│   Frontend     │        API Layer           │    Data Layer     │
│  React/TS      │  FastAPI + Celery + Redis  │  PG/TimescaleDB   │
│  CodeMirror    │  WebSocket (progress)      │  DuckDB + Parquet │
│  Plotly        │  REST (CRUD)               │  Parquet cache    │
└────────────────┴────────────────────────────┴───────────────────┘

Backtest Pipeline:
Strategy Code → Validator (AST sandbox) → Data Loader (yfinance/Binance/CSV)
→ Signal Generator (sandboxed exec) → VectorBT Engine
→ Analytics (Monte Carlo, Walk-Forward, Stress Test)
→ Report Generator (HTML/Excel) → WebSocket → React UI
```

## Services

| Service  | Port | Description |
|----------|------|-------------|
| Frontend | 3000 | React TypeScript UI |
| Backend  | 8000 | FastAPI REST + WebSocket |
| Flower   | 5555 | Celery task monitor |
| Postgres | 5432 | TimescaleDB (OHLCV hypertables) |
| Redis    | 6379 | Cache + Celery broker |

---

## Writing a Strategy

Your strategy code must define `generate_signals(df)`:

```python
import pandas_ta as ta

def generate_signals(df):
    """
    Args:
        df: OHLCV DataFrame with columns:
            open, high, low, close, volume, returns, log_returns

    Returns:
        DataFrame with 'signal' column:
            1  = enter long
           -1  = enter short / exit long
            0  = flat / no change
    """
    fast = params.get('fast_period', 10)  # params dict is injected
    slow = params.get('slow_period', 30)

    df['ema_fast'] = ta.ema(df['close'], length=fast)
    df['ema_slow'] = ta.ema(df['close'], length=slow)

    df['signal'] = 0
    df.loc[(df['ema_fast'] > df['ema_slow']) &
           (df['ema_fast'].shift(1) <= df['ema_slow'].shift(1)), 'signal'] = 1
    df.loc[(df['ema_fast'] < df['ema_slow']) &
           (df['ema_fast'].shift(1) >= df['ema_slow'].shift(1)), 'signal'] = -1

    return df
```

### Available in strategy sandbox

| Library | Import as | Purpose |
|---------|-----------|---------|
| pandas | `pd` or `pandas` | DataFrames |
| numpy | `np` or `numpy` | Math |
| pandas_ta | `ta` or `pandas_ta` | 130+ indicators |
| TA-Lib | `talib` | C-speed indicators |
| `params` | — | Strategy parameters dict |

### Position sizing

```python
def generate_signals(df):
    df['signal'] = 0
    df['position_size'] = 0.0   # optional: fraction of capital (0–1)

    # Long with 50% of capital
    df.loc[some_condition, 'signal'] = 1
    df.loc[some_condition, 'position_size'] = 0.5

    return df
```

---

## API Reference

### Submit Backtest
```http
POST /api/backtests/run
Content-Type: application/json

{
  "strategy_code": "...",
  "symbols": ["AAPL", "MSFT"],
  "timeframe": "1d",
  "start_date": "2020-01-01",
  "end_date": "2024-01-01",
  "initial_capital": 100000,
  "commission": 0.001,
  "allow_short": true
}
```

### Validate Strategy
```http
POST /api/backtests/validate
Content-Type: application/json

{ "code": "..." }
```

### Poll Status
```http
GET /api/backtests/{backtest_id}/status
GET /api/backtests/{backtest_id}/result
```

### Real-time Progress
```javascript
const ws = new WebSocket(`ws://localhost:8000/ws/backtest/${backtest_id}`);
ws.onmessage = (e) => {
  const { step, progress, message } = JSON.parse(e.data);
  console.log(`${progress}% — ${message}`);
};
```

### Generate Report
```http
POST /api/reports/generate
Content-Type: application/json

{ "backtest_id": "...", "format": "html", "strategy_name": "My EMA Strategy" }
```

### Fetch Market Data
```http
POST /api/data/fetch
Content-Type: application/json

{
  "symbols": ["NIFTY50.NS", "RELIANCE.NS"],
  "timeframe": "1d",
  "start_date": "2022-01-01",
  "source": "yfinance"
}
```

---

## Performance Metrics Reference

| Category | Metric | Description |
|----------|--------|-------------|
| Returns | Total Return % | Overall gain/loss |
| Returns | CAGR % | Compound annual growth rate |
| Risk | Max Drawdown % | Largest peak-to-trough loss |
| Risk | Annual Volatility % | Annualised std dev of returns |
| Risk | VaR 95% | Value at Risk (daily) |
| Risk | CVaR 95% | Conditional VaR (expected shortfall) |
| Ratios | Sharpe Ratio | Risk-adjusted return (rf=5%) |
| Ratios | Sortino Ratio | Downside deviation adjusted |
| Ratios | Calmar Ratio | CAGR / Max Drawdown |
| Ratios | Omega Ratio | Probability-weighted gain/loss |
| Trades | Win Rate % | % of profitable trades |
| Trades | Profit Factor | Gross profit / Gross loss |
| Trades | Expectancy | Expected $ per trade |

---

## Supported Data Sources

| Source | Free | Assets |
|--------|------|--------|
| Yahoo Finance | ✅ | Stocks, ETFs, Indices, Forex, Crypto |
| Binance | ✅ | Crypto |
| CSV Upload | ✅ | Any |
| Alpha Vantage | API key | Stocks, Forex |
| Twelve Data | API key | Stocks, Crypto, Forex |
| NSE/BSE | via yfinance | Indian equities (.NS/.BO suffix) |

### Indian Market Symbols
```
NIFTY 50:    ^NSEI
NIFTY Bank:  ^NSEBANK
Reliance:    RELIANCE.NS
TCS:         TCS.NS
HDFC Bank:   HDFCBANK.NS
Infosys:     INFY.NS
```

---

## Advanced Analytics

### Monte Carlo Simulation
Runs 5,000 randomised trade sequences (resampling actual P&L with replacement)
to compute return distribution and probability of profitability.

### Walk-Forward Analysis
Splits the backtest period into N windows, tests out-of-sample performance
in each, and computes efficiency ratio (OOS/IS return).

### Stress Testing
Evaluates strategy performance during:
- 2000 Dot-Com Crash
- 2008 Financial Crisis
- 2020 COVID Crash
- 2022 Bear Market

---

## Running Tests

```bash
cd backend
pip install pytest
pytest tests/test_core.py -v
```

---

## Development Commands

```bash
# Start all services
docker compose up -d

# View logs
docker compose logs -f backend worker

# Restart just the API
docker compose restart backend

# Run tests inside container
docker compose exec backend pytest tests/ -v

# Access PostgreSQL
docker compose exec postgres psql -U stratedge -d stratedge

# Access Redis CLI
docker compose exec redis redis-cli

# Stop everything
docker compose down

# Full reset (deletes all data)
bash install.sh --reset
```

---

## Production Hardening

1. **Change secret key**: `openssl rand -hex 32` → set in `.env`
2. **Add authentication**: Implement JWT auth in `app/api/routes/auth.py`
3. **HTTPS**: Add nginx reverse proxy with SSL termination
4. **Rate limiting**: Add `slowapi` to FastAPI
5. **Data retention**: Configure TimescaleDB compression policies
6. **Monitoring**: Add Prometheus metrics + Grafana dashboard
7. **Backup**: Schedule PostgreSQL dumps + Parquet file backups

---

## File Structure

```
stratedge-pro/
├── docker-compose.yml          # Full stack orchestration
├── install.sh                  # One-command setup
├── .env                        # Environment (auto-created)
│
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app/
│       ├── main.py             # FastAPI application
│       ├── celery_app.py       # Celery configuration
│       ├── core/
│       │   ├── config.py       # Settings
│       │   └── database.py     # Async SQLAlchemy
│       ├── engines/
│       │   ├── strategy_validator.py   # AST sandbox
│       │   ├── data_loader.py          # Multi-source data
│       │   ├── backtest_engine.py      # VectorBT core
│       │   ├── analytics_engine.py     # Monte Carlo etc.
│       │   └── backtest_tasks.py       # Celery task
│       ├── api/routes/
│       │   ├── backtests.py    # Submit/poll backtests
│       │   ├── strategies.py   # CRUD strategies
│       │   ├── data.py         # Data management
│       │   ├── reports.py      # Report generation
│       │   └── websocket.py    # Real-time progress
│       └── services/
│           └── report_generator.py    # HTML/Excel reports
│
├── frontend/
│   ├── Dockerfile
│   ├── package.json
│   └── src/
│       ├── App.tsx             # Complete UI
│       └── index.tsx           # Entry point
│
├── data/
│   └── sample_strategies/
│       └── strategy_library.py # 6 ready-to-use strategies
│
├── docker/
│   └── init.sql                # TimescaleDB schema
│
└── backend/tests/
    └── test_core.py            # 20+ unit tests
```

---

Built with FastAPI · VectorBT · React · TimescaleDB · Redis · Celery
