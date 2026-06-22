"""
StratEdge Pro — Unit Tests
Run: pytest backend/tests/ -v
"""
import sys
import os
import pytest
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ─── Strategy Validator Tests ─────────────────────────────────────────────────

class TestStrategyValidator:
    def setup_method(self):
        from app.engines.strategy_validator import StrategyValidator
        self.validator = StrategyValidator()

    def test_valid_simple_strategy(self):
        code = """
import pandas_ta as ta

def generate_signals(df):
    df['signal'] = 0
    return df
"""
        result = self.validator.validate(code)
        assert result.is_valid is True
        assert len(result.errors) == 0

    def test_blocks_os_import(self):
        code = """
import os

def generate_signals(df):
    os.system('rm -rf /')
    df['signal'] = 0
    return df
"""
        result = self.validator.validate(code)
        assert result.is_valid is False
        assert any("os" in e for e in result.errors)

    def test_blocks_subprocess(self):
        code = """
import subprocess

def generate_signals(df):
    subprocess.run(['whoami'])
    df['signal'] = 0
    return df
"""
        result = self.validator.validate(code)
        assert result.is_valid is False

    def test_blocks_eval(self):
        code = """
def generate_signals(df):
    eval('__import__("os").system("id")')
    df['signal'] = 0
    return df
"""
        result = self.validator.validate(code)
        assert result.is_valid is False

    def test_missing_generate_signals(self):
        code = """
def some_random_function(df):
    return df
"""
        result = self.validator.validate(code)
        assert result.is_valid is False
        assert any("generate_signals" in e or "on_bar" in e for e in result.errors)

    def test_syntax_error(self):
        code = "def generate_signals(df):\n  return df\n  if True"
        result = self.validator.validate(code)
        assert result.is_valid is False
        assert any("Syntax" in e or "syntax" in e or "parse" in e.lower() for e in result.errors)

    def test_detects_ema_indicator(self):
        code = """
import pandas_ta as ta

def generate_signals(df):
    df['ema'] = ta.ema(df['close'], length=10)
    df['signal'] = 0
    return df
"""
        result = self.validator.validate(code)
        assert "EMA" in result.detected_indicators

    def test_detects_rsi_indicator(self):
        code = """
import pandas_ta as ta

def generate_signals(df):
    df['rsi'] = ta.rsi(df['close'], length=14)
    df['signal'] = 0
    return df
"""
        result = self.validator.validate(code)
        assert "RSI" in result.detected_indicators

    def test_warns_on_unknown_import(self):
        code = """
import some_unknown_lib

def generate_signals(df):
    df['signal'] = 0
    return df
"""
        result = self.validator.validate(code)
        assert len(result.warnings) > 0

    def test_complexity_detection(self):
        short_code = "def generate_signals(df):\n    df['signal'] = 0\n    return df"
        result = self.validator.validate(short_code)
        assert result.estimated_complexity == "low"


# ─── Sandbox Execution Tests ──────────────────────────────────────────────────

class TestStrategyExecutionSandbox:
    def setup_method(self):
        from app.engines.strategy_validator import StrategyExecutionSandbox
        self.sandbox = StrategyExecutionSandbox()
        # Build minimal OHLCV DataFrame
        dates = pd.date_range("2023-01-01", periods=100, freq="D", tz="UTC")
        np.random.seed(42)
        close = 100 + np.cumsum(np.random.randn(100))
        self.df = pd.DataFrame({
            "open": close - np.random.rand(100),
            "high": close + np.random.rand(100),
            "low": close - np.random.rand(100),
            "close": close,
            "volume": np.random.randint(1_000_000, 5_000_000, 100).astype(float),
        }, index=dates)

    def test_basic_signal_generation(self):
        code = """
def generate_signals(df):
    df['signal'] = 0
    df.loc[df['close'] > df['close'].mean(), 'signal'] = 1
    df.loc[df['close'] < df['close'].mean(), 'signal'] = -1
    return df
"""
        result = self.sandbox.execute_strategy(code, self.df)
        assert "signals" in result
        assert len(result["signals"]) == 100
        assert set(result["signals"].unique()).issubset({-1, 0, 1})

    def test_returns_dataframe_error(self):
        from app.engines.strategy_validator import StrategyExecutionError
        code = """
def generate_signals(df):
    return "not a dataframe"
"""
        with pytest.raises(StrategyExecutionError, match="DataFrame"):
            self.sandbox.execute_strategy(code, self.df)

    def test_missing_signal_column_error(self):
        from app.engines.strategy_validator import StrategyExecutionError
        code = """
def generate_signals(df):
    df['not_signal'] = 1
    return df
"""
        with pytest.raises(StrategyExecutionError, match="signal"):
            self.sandbox.execute_strategy(code, self.df)

    def test_parameters_available(self):
        code = """
def generate_signals(df):
    threshold = params.get('threshold', 100)
    df['signal'] = 0
    df.loc[df['close'] > threshold, 'signal'] = 1
    return df
"""
        result = self.sandbox.execute_strategy(code, self.df, parameters={"threshold": 105})
        assert "signals" in result

    def test_numpy_available(self):
        code = """
def generate_signals(df):
    df['signal'] = np.where(df['close'] > df['close'].mean(), 1, -1)
    return df
"""
        result = self.sandbox.execute_strategy(code, self.df)
        assert len(result["signals"]) == 100

    def test_pandas_ta_available(self):
        code = """
import pandas_ta as ta

def generate_signals(df):
    df['rsi'] = ta.rsi(df['close'], length=14)
    df['signal'] = 0
    df.loc[df['rsi'] < 30, 'signal'] = 1
    return df
"""
        try:
            result = self.sandbox.execute_strategy(code, self.df)
            assert "signals" in result
        except Exception as e:
            # pandas_ta may not be installed in test env
            pytest.skip(f"pandas_ta not available: {e}")


# ─── Analytics Engine Tests ───────────────────────────────────────────────────

class TestMonteCarloEngine:
    def setup_method(self):
        from app.engines.analytics_engine import MonteCarloEngine
        self.mc = MonteCarloEngine(n_simulations=500, seed=42)  # smaller for tests

    def _make_trades(self, n=50):
        np.random.seed(42)
        pnl = np.random.normal(100, 500, n)
        return pd.DataFrame({"PnL": pnl})

    def test_returns_expected_keys(self):
        trades = self._make_trades()
        result = self.mc.run(trades, initial_capital=100_000)
        for key in ["n_simulations", "median_return_pct", "prob_profitable_pct",
                    "percentile_curves", "p95_max_dd_pct"]:
            assert key in result, f"Missing key: {key}"

    def test_probability_between_0_and_100(self):
        trades = self._make_trades()
        result = self.mc.run(trades)
        assert 0 <= result["prob_profitable_pct"] <= 100

    def test_empty_trades_returns_error(self):
        result = self.mc.run(pd.DataFrame(), initial_capital=100_000)
        assert "error" in result

    def test_percentile_curves_have_correct_length(self):
        trades = self._make_trades(30)
        result = self.mc.run(trades)
        curves = result["percentile_curves"]
        assert len(curves["p50"]) == 31  # n_trades + 1 (including start)


class TestWalkForwardAnalyzer:
    def setup_method(self):
        from app.engines.analytics_engine import WalkForwardAnalyzer
        self.wfa = WalkForwardAnalyzer(n_splits=3)

    def _make_equity(self, n=300, trend=True):
        np.random.seed(42)
        dates = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
        if trend:
            vals = 100_000 + np.cumsum(np.random.normal(50, 500, n))
        else:
            vals = 100_000 + np.cumsum(np.random.normal(-50, 500, n))
        return pd.Series(vals, index=dates)

    def test_returns_windows(self):
        equity = self._make_equity()
        result = self.wfa.run(equity)
        assert "windows" in result
        assert result["n_windows"] > 0

    def test_profitable_pct_range(self):
        equity = self._make_equity()
        result = self.wfa.run(equity)
        assert 0 <= result["profitable_pct"] <= 100

    def test_verdict_present(self):
        equity = self._make_equity()
        result = self.wfa.run(equity)
        assert "verdict" in result
        assert len(result["verdict"]) > 0


class TestStressTestEngine:
    def setup_method(self):
        from app.engines.analytics_engine import StressTestEngine
        self.ste = StressTestEngine()

    def _make_equity(self):
        dates = pd.date_range("2000-01-01", "2024-12-31", freq="D", tz="UTC")
        np.random.seed(42)
        vals = 100_000 * np.cumprod(1 + np.random.normal(0.0003, 0.01, len(dates)))
        return pd.Series(vals, index=dates)

    def test_all_scenarios_present(self):
        equity = self._make_equity()
        result = self.ste.analyze(equity)
        expected = {"2008_financial_crisis", "2020_covid_crash", "2022_bear_market", "2000_dot_com"}
        assert expected.issubset(set(result.keys()))

    def test_analyzed_scenarios_have_return(self):
        equity = self._make_equity()
        result = self.ste.analyze(equity)
        for s in result.values():
            if s.get("status") == "analyzed":
                assert "period_return_pct" in s
                assert "max_drawdown_pct" in s


# ─── Backtest Engine Tests ────────────────────────────────────────────────────

class TestBacktestEngine:
    def _make_data_and_signals(self, n=252):
        np.random.seed(42)
        dates = pd.date_range("2022-01-01", periods=n, freq="D", tz="UTC")
        close = 150 + np.cumsum(np.random.normal(0.05, 1.5, n))
        df = pd.DataFrame({
            "open": close - 0.5,
            "high": close + np.random.rand(n),
            "low": close - np.random.rand(n),
            "close": close,
            "volume": np.random.randint(1e6, 5e6, n).astype(float),
            "returns": np.concatenate([[0], np.diff(close) / close[:-1]]),
            "log_returns": np.concatenate([[0], np.log(close[1:] / close[:-1])]),
        }, index=dates)
        # Simple alternating signals
        signal = pd.Series(0, index=dates)
        signal.iloc[::20] = 1   # Buy every 20 bars
        signal.iloc[10::20] = -1  # Exit 10 bars later
        return {"AAPL": df}, {"AAPL": signal}

    def test_backtest_runs_without_error(self):
        from app.engines.backtest_engine import BacktestEngine, BacktestConfig
        data, signals = self._make_data_and_signals()
        config = BacktestConfig(
            symbols=["AAPL"], timeframe="1d",
            start_date="2022-01-01", end_date="2022-12-31",
            initial_capital=100_000,
        )
        engine = BacktestEngine(config)
        result = engine.run(data, signals)
        assert result.error is None
        assert result.metrics is not None

    def test_metrics_have_required_keys(self):
        from app.engines.backtest_engine import BacktestEngine, BacktestConfig
        data, signals = self._make_data_and_signals()
        config = BacktestConfig(
            symbols=["AAPL"], timeframe="1d",
            start_date="2022-01-01", end_date="2022-12-31",
        )
        engine = BacktestEngine(config)
        result = engine.run(data, signals)
        required = ["total_return_pct", "sharpe_ratio", "max_drawdown_pct",
                    "win_rate_pct", "total_trades", "profit_factor"]
        for k in required:
            assert k in result.metrics, f"Missing metric: {k}"

    def test_equity_curve_starts_at_initial_capital(self):
        from app.engines.backtest_engine import BacktestEngine, BacktestConfig
        data, signals = self._make_data_and_signals()
        initial = 50_000
        config = BacktestConfig(
            symbols=["AAPL"], timeframe="1d",
            start_date="2022-01-01", end_date="2022-12-31",
            initial_capital=initial,
        )
        engine = BacktestEngine(config)
        result = engine.run(data, signals)
        assert result.equity_curve is not None
        # First value should be close to initial capital
        first_val = result.equity_curve.iloc[0]
        assert abs(first_val - initial) / initial < 0.15  # within 15%


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
