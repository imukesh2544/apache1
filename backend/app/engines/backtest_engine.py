"""
StratEdge Pro - Core Backtest Engine
Runs strategies using VectorBT (vectorized, fast) with comprehensive metrics.
Also supports Backtrader for event-driven strategies.
"""
import time
import numpy as np
import pandas as pd
import structlog
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime

log = structlog.get_logger()


@dataclass
class BacktestConfig:
    symbols: List[str]
    timeframe: str
    start_date: str
    end_date: str
    initial_capital: float = 100_000.0
    commission: float = 0.001        # 0.1%
    slippage: float = 0.0005         # 0.05%
    spread: float = 0.0
    engine: str = "vectorbt"         # vectorbt | backtrader
    position_sizing: str = "fixed"   # fixed | percent | kelly | atr
    risk_per_trade: float = 0.02     # 2% risk per trade
    max_positions: int = 1
    leverage: float = 1.0
    allow_short: bool = True
    benchmark: str = "^GSPC"        # S&P 500 benchmark


@dataclass
class BacktestResult:
    config: BacktestConfig
    metrics: Dict[str, Any] = field(default_factory=dict)
    equity_curve: pd.Series = None
    drawdown_curve: pd.Series = None
    trades: pd.DataFrame = None
    monthly_returns: pd.DataFrame = None
    signals: pd.DataFrame = None
    benchmark_metrics: Dict[str, Any] = field(default_factory=dict)
    execution_time: float = 0.0
    error: Optional[str] = None


class BacktestEngine:
    """
    Institutional-grade backtesting engine.
    Runs vectorized backtests with full performance analytics.
    """

    def __init__(self, config: BacktestConfig):
        self.config = config

    def run(
        self,
        data: Dict[str, pd.DataFrame],
        signals: Dict[str, pd.Series],
        position_sizes: Optional[Dict[str, pd.Series]] = None,
    ) -> BacktestResult:
        """
        Execute backtest.

        Args:
            data: {symbol: OHLCV DataFrame}
            signals: {symbol: Series with values 1/0/-1}
            position_sizes: optional {symbol: Series with sizes}

        Returns:
            BacktestResult with all metrics
        """
        start_time = time.time()
        result = BacktestResult(config=self.config)

        try:
            if self.config.engine == "vectorbt":
                result = self._run_vectorbt(data, signals, position_sizes)
            else:
                result = self._run_backtrader(data, signals)

            result.execution_time = round(time.time() - start_time, 3)
            log.info("backtest_complete",
                     execution_time=result.execution_time,
                     total_return=result.metrics.get("total_return_pct"))

        except Exception as e:
            import traceback
            result.error = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            log.error("backtest_failed", error=str(e))

        return result

    def _run_vectorbt(
        self,
        data: Dict[str, pd.DataFrame],
        signals: Dict[str, pd.Series],
        position_sizes: Optional[Dict[str, pd.Series]] = None,
    ) -> BacktestResult:
        import vectorbt as vbt

        result = BacktestResult(config=self.config)
        all_portfolios = []
        all_trade_lists = []

        for symbol, df in data.items():
            if symbol not in signals:
                continue

            signal = signals[symbol].reindex(df.index).fillna(0)
            close = df["close"]
            high = df["high"]
            low = df["low"]

            # Generate entries/exits
            entries = signal == 1
            exits = signal == -1

            if self.config.allow_short:
                short_entries = signal == -1
                short_exits = signal == 1
            else:
                short_entries = pd.Series(False, index=df.index)
                short_exits = pd.Series(False, index=df.index)

            # Build size array
            if position_sizes and symbol in position_sizes:
                size = position_sizes[symbol].reindex(df.index).fillna(0.1)
            else:
                size = self._calculate_position_size(df, signal)

            # Create portfolio
            pf = vbt.Portfolio.from_signals(
                close=close,
                entries=entries,
                exits=exits,
                short_entries=short_entries if self.config.allow_short else None,
                short_exits=short_exits if self.config.allow_short else None,
                init_cash=self.config.initial_capital,
                fees=self.config.commission,
                slippage=self.config.slippage,
                size=size,
                size_type="percent",
                upon_opposite_entry="close",
                freq=self._timeframe_to_freq(self.config.timeframe),
            )

            all_portfolios.append(pf)

            # Extract trades
            trades_df = pf.trades.records_readable
            trades_df["symbol"] = symbol
            all_trade_lists.append(trades_df)

        if not all_portfolios:
            raise ValueError("No portfolios generated — check signals")

        # Combine portfolios (first symbol for single-asset, merge for multi)
        primary_pf = all_portfolios[0]

        # Extract equity curve
        equity = primary_pf.value()
        result.equity_curve = equity

        # Drawdown curve
        drawdown = primary_pf.drawdown() * 100
        result.drawdown_curve = drawdown

        # All trades
        result.trades = pd.concat(all_trade_lists, ignore_index=True) if all_trade_lists else pd.DataFrame()

        # Compute comprehensive metrics
        result.metrics = self._compute_metrics(primary_pf, equity, result.trades)

        # Monthly returns
        result.monthly_returns = self._compute_monthly_returns(equity)

        # Store signals for charting
        first_symbol = list(data.keys())[0]
        result.signals = pd.DataFrame({
            "close": data[first_symbol]["close"],
            "signal": signals.get(first_symbol, pd.Series(0, index=data[first_symbol].index)),
        })

        return result

    def _compute_metrics(self, pf, equity: pd.Series, trades: pd.DataFrame) -> Dict:
        """Compute institutional-grade performance metrics."""
        import quantstats as qs

        returns = equity.pct_change().dropna()
        total_days = len(equity)

        # Basic returns
        total_return = (equity.iloc[-1] / equity.iloc[0] - 1) * 100
        years = total_days / 252
        cagr = ((equity.iloc[-1] / equity.iloc[0]) ** (1 / max(years, 0.01)) - 1) * 100

        # Drawdown analysis
        roll_max = equity.expanding().max()
        drawdown = (equity - roll_max) / roll_max
        max_dd = drawdown.min() * 100
        avg_dd = drawdown[drawdown < 0].mean() * 100 if (drawdown < 0).any() else 0

        # Duration of max drawdown
        dd_start = drawdown.idxmin()
        recovery = equity[dd_start:][equity[dd_start:] >= roll_max[dd_start]]
        dd_duration = (recovery.index[0] - dd_start).days if len(recovery) > 0 else total_days

        # Risk metrics
        ann_vol = returns.std() * np.sqrt(252) * 100
        rf_rate = 0.05  # 5% risk-free rate

        # Sharpe Ratio
        excess_returns = returns - rf_rate / 252
        sharpe = (excess_returns.mean() / returns.std() * np.sqrt(252)
                  if returns.std() > 0 else 0)

        # Sortino Ratio
        downside = returns[returns < 0].std() * np.sqrt(252)
        sortino = ((returns.mean() - rf_rate / 252) * 252 / downside
                   if downside > 0 else 0)

        # Calmar Ratio
        calmar = (cagr / abs(max_dd)) if max_dd != 0 else 0

        # Trade statistics
        if len(trades) > 0:
            winning = trades[trades["PnL"] > 0]
            losing = trades[trades["PnL"] <= 0]

            win_rate = len(winning) / len(trades) * 100
            avg_win = winning["PnL"].mean() if len(winning) > 0 else 0
            avg_loss = abs(losing["PnL"].mean()) if len(losing) > 0 else 0
            profit_factor = (winning["PnL"].sum() / abs(losing["PnL"].sum())
                             if losing["PnL"].sum() != 0 else float("inf"))
            expectancy = (win_rate / 100 * avg_win) - ((1 - win_rate / 100) * avg_loss)
            largest_win = trades["PnL"].max()
            largest_loss = trades["PnL"].min()
            total_trades = len(trades)
            avg_trade = trades["PnL"].mean()

            # Consecutive wins/losses
            pnl_signs = (trades["PnL"] > 0).astype(int)
            consec_wins = self._max_consecutive(pnl_signs, 1)
            consec_losses = self._max_consecutive(pnl_signs, 0)

            avg_holding = (pd.to_datetime(trades["Exit Timestamp"]) -
                           pd.to_datetime(trades["Entry Timestamp"])).mean()
        else:
            win_rate = avg_win = avg_loss = profit_factor = expectancy = 0
            largest_win = largest_loss = total_trades = avg_trade = 0
            consec_wins = consec_losses = 0
            avg_holding = pd.Timedelta(0)

        # VaR & CVaR
        var_95 = np.percentile(returns, 5) * 100
        cvar_95 = returns[returns <= np.percentile(returns, 5)].mean() * 100

        # Omega Ratio
        threshold = rf_rate / 252
        gains = returns[returns > threshold] - threshold
        losses = threshold - returns[returns <= threshold]
        omega = gains.sum() / losses.sum() if losses.sum() > 0 else float("inf")

        return {
            # Returns
            "total_return_pct": round(total_return, 2),
            "cagr_pct": round(cagr, 2),
            "final_equity": round(equity.iloc[-1], 2),
            "initial_capital": self.config.initial_capital,

            # Risk
            "max_drawdown_pct": round(max_dd, 2),
            "avg_drawdown_pct": round(avg_dd, 2),
            "max_drawdown_duration_days": dd_duration,
            "annual_volatility_pct": round(ann_vol, 2),
            "var_95_pct": round(var_95, 2),
            "cvar_95_pct": round(cvar_95, 2),

            # Ratios
            "sharpe_ratio": round(sharpe, 3),
            "sortino_ratio": round(sortino, 3),
            "calmar_ratio": round(calmar, 3),
            "omega_ratio": round(omega, 3),

            # Trade stats
            "total_trades": int(total_trades),
            "win_rate_pct": round(win_rate, 2),
            "profit_factor": round(profit_factor, 3),
            "expectancy": round(expectancy, 2),
            "avg_trade_pnl": round(avg_trade, 2),
            "avg_winning_trade": round(avg_win, 2),
            "avg_losing_trade": round(avg_loss, 2),
            "largest_winner": round(largest_win, 2),
            "largest_loser": round(largest_loss, 2),
            "max_consecutive_wins": int(consec_wins),
            "max_consecutive_losses": int(consec_losses),
            "avg_holding_period": str(avg_holding),

            # Misc
            "total_bars": total_days,
            "backtest_period_years": round(years, 2),
        }

    def _compute_monthly_returns(self, equity: pd.Series) -> pd.DataFrame:
        """Build monthly returns matrix for heatmap."""
        monthly = equity.resample("ME").last().pct_change() * 100
        monthly.index = pd.to_datetime(monthly.index)
        df = pd.DataFrame({
            "year": monthly.index.year,
            "month": monthly.index.month,
            "return": monthly.values,
        }).dropna()
        return df.pivot(index="year", columns="month", values="return").round(2)

    def _calculate_position_size(
        self, df: pd.DataFrame, signal: pd.Series
    ) -> pd.Series:
        """Calculate position size based on config."""
        if self.config.position_sizing == "fixed":
            return pd.Series(0.95, index=df.index)  # 95% of capital

        elif self.config.position_sizing == "percent":
            return pd.Series(self.config.risk_per_trade, index=df.index)

        elif self.config.position_sizing == "atr":
            # ATR-based position sizing
            atr = self._compute_atr(df, period=14)
            dollar_risk = self.config.initial_capital * self.config.risk_per_trade
            share_size = dollar_risk / (atr * 2)  # 2x ATR stop
            position_value = share_size * df["close"]
            size_pct = (position_value / self.config.initial_capital).clip(0.01, 0.99)
            return size_pct

        return pd.Series(0.95, index=df.index)

    def _compute_atr(self, df: pd.DataFrame, period: int = 14) -> pd.Series:
        high_low = df["high"] - df["low"]
        high_close = (df["high"] - df["close"].shift()).abs()
        low_close = (df["low"] - df["close"].shift()).abs()
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        return true_range.ewm(span=period, adjust=False).mean()

    def _max_consecutive(self, series: pd.Series, value: int) -> int:
        max_count = count = 0
        for v in series:
            if v == value:
                count += 1
                max_count = max(max_count, count)
            else:
                count = 0
        return max_count

    def _timeframe_to_freq(self, tf: str) -> str:
        mapping = {
            "1m": "1T", "5m": "5T", "15m": "15T", "30m": "30T",
            "1h": "1H", "4h": "4H", "1d": "1D", "1wk": "1W", "1mo": "1ME",
        }
        return mapping.get(tf, "1D")

    def _run_backtrader(self, data, signals) -> BacktestResult:
        """Backtrader event-driven engine (for on_bar strategies)."""
        raise NotImplementedError("Backtrader engine coming soon")
