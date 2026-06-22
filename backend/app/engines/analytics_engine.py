"""
Advanced Analytics Engine
Monte Carlo, Walk Forward Analysis, Sensitivity Analysis, Stress Testing
"""
import numpy as np
import pandas as pd
import structlog
from typing import Dict, List, Any, Tuple, Optional
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor, as_completed

log = structlog.get_logger()


class MonteCarloEngine:
    """
    Monte Carlo simulation for strategy robustness testing.
    Simulates 10,000 randomized trade sequences.
    """

    def __init__(self, n_simulations: int = 10_000, seed: int = 42):
        self.n_simulations = n_simulations
        self.rng = np.random.default_rng(seed)

    def run(
        self,
        trades: pd.DataFrame,
        initial_capital: float = 100_000,
    ) -> Dict[str, Any]:
        """
        Run Monte Carlo on trade returns.

        Method: Resample actual trade P&L with replacement n times,
        compute equity curves, extract distribution statistics.
        """
        if len(trades) == 0:
            return {"error": "No trades to simulate"}

        pnl_col = "PnL" if "PnL" in trades.columns else "pnl"
        if pnl_col not in trades.columns:
            return {"error": f"Trades missing PnL column. Got: {list(trades.columns)}"}

        trade_returns = trades[pnl_col].values
        n_trades = len(trade_returns)

        # Run simulations
        all_final_values = np.zeros(self.n_simulations)
        all_max_drawdowns = np.zeros(self.n_simulations)
        percentile_curves = []

        # Vectorized simulation (much faster than loops)
        sim_matrix = self.rng.choice(trade_returns,
                                      size=(self.n_simulations, n_trades),
                                      replace=True)
        equity_matrix = initial_capital + np.cumsum(sim_matrix, axis=1)
        equity_matrix = np.hstack([
            np.full((self.n_simulations, 1), initial_capital),
            equity_matrix
        ])

        # Final values
        all_final_values = equity_matrix[:, -1]

        # Max drawdowns per simulation
        roll_max = np.maximum.accumulate(equity_matrix, axis=1)
        drawdowns = (equity_matrix - roll_max) / roll_max
        all_max_drawdowns = drawdowns.min(axis=1) * 100

        # Percentile curves for chart
        percentiles = [5, 25, 50, 75, 95]
        percentile_curves = {
            f"p{p}": np.percentile(equity_matrix, p, axis=0).tolist()
            for p in percentiles
        }

        # Statistics
        final_returns = (all_final_values / initial_capital - 1) * 100

        return {
            "n_simulations": self.n_simulations,
            "n_trades": n_trades,

            # Return distribution
            "median_return_pct": float(np.median(final_returns)),
            "mean_return_pct": float(np.mean(final_returns)),
            "p5_return_pct": float(np.percentile(final_returns, 5)),
            "p25_return_pct": float(np.percentile(final_returns, 25)),
            "p75_return_pct": float(np.percentile(final_returns, 75)),
            "p95_return_pct": float(np.percentile(final_returns, 95)),
            "prob_profitable_pct": float((all_final_values > initial_capital).mean() * 100),
            "prob_loss_50pct": float((final_returns < -50).mean() * 100),

            # Drawdown distribution
            "median_max_dd_pct": float(np.median(all_max_drawdowns)),
            "p95_max_dd_pct": float(np.percentile(all_max_drawdowns, 95)),
            "worst_dd_pct": float(all_max_drawdowns.min()),

            # Equity curve percentiles (for chart)
            "percentile_curves": percentile_curves,
            "x_axis": list(range(n_trades + 1)),

            # Final value distribution histogram
            "final_values_hist": {
                "counts": np.histogram(all_final_values, bins=50)[0].tolist(),
                "edges": np.histogram(all_final_values, bins=50)[1].tolist(),
            },
        }


class WalkForwardAnalyzer:
    """
    Walk Forward Analysis: Tests if strategy parameters are robust
    across different time periods.
    """

    def __init__(self, n_splits: int = 5, train_ratio: float = 0.7):
        self.n_splits = n_splits
        self.train_ratio = train_ratio

    def run(
        self,
        equity_curve: pd.Series,
        window_size: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Split equity curve into train/test windows and compute
        out-of-sample performance for each window.
        """
        n = len(equity_curve)
        if window_size is None:
            window_size = n // self.n_splits

        results = []
        for i in range(self.n_splits):
            start_idx = i * (n // self.n_splits)
            end_idx = min(start_idx + window_size, n)
            split_idx = start_idx + int((end_idx - start_idx) * self.train_ratio)

            train_equity = equity_curve.iloc[start_idx:split_idx]
            test_equity = equity_curve.iloc[split_idx:end_idx]

            if len(train_equity) < 5 or len(test_equity) < 2:
                continue

            train_return = (train_equity.iloc[-1] / train_equity.iloc[0] - 1) * 100
            test_return = (test_equity.iloc[-1] / test_equity.iloc[0] - 1) * 100

            # Efficiency ratio: test/train (1.0 = perfectly consistent)
            efficiency = (test_return / train_return) if train_return != 0 else 0

            results.append({
                "window": i + 1,
                "train_start": str(train_equity.index[0].date()),
                "train_end": str(train_equity.index[-1].date()),
                "test_start": str(test_equity.index[0].date()),
                "test_end": str(test_equity.index[-1].date()),
                "train_return_pct": round(train_return, 2),
                "test_return_pct": round(test_return, 2),
                "efficiency_ratio": round(efficiency, 3),
                "is_profitable": test_return > 0,
            })

        if not results:
            return {"error": "Insufficient data for walk-forward analysis"}

        profitable_windows = sum(1 for r in results if r["is_profitable"])
        avg_efficiency = np.mean([r["efficiency_ratio"] for r in results])

        return {
            "windows": results,
            "n_windows": len(results),
            "profitable_windows": profitable_windows,
            "profitable_pct": round(profitable_windows / len(results) * 100, 1),
            "avg_efficiency_ratio": round(avg_efficiency, 3),
            "verdict": self._verdict(avg_efficiency, profitable_windows, len(results)),
        }

    def _verdict(self, efficiency: float, profitable: int, total: int) -> str:
        profit_rate = profitable / total if total > 0 else 0
        if efficiency > 0.7 and profit_rate >= 0.8:
            return "ROBUST - Strategy performs consistently out-of-sample"
        elif efficiency > 0.4 and profit_rate >= 0.6:
            return "MODERATE - Some consistency but room for overfitting"
        else:
            return "FRAGILE - Strategy may be over-optimized to historical data"


class SensitivityAnalyzer:
    """
    Parameter sensitivity analysis.
    Tests how performance changes across parameter ranges.
    """

    def generate_heatmap_data(
        self,
        base_metrics: Dict[str, float],
        param1_values: List[float],
        param2_values: List[float],
        metric_name: str = "sharpe_ratio",
    ) -> Dict[str, Any]:
        """
        Generate data for a 2D sensitivity heatmap.
        Note: Actual re-running requires calling the backtest engine multiple times.
        This provides the structure for the frontend heatmap visualization.
        """
        return {
            "param1_values": param1_values,
            "param2_values": param2_values,
            "metric": metric_name,
            "matrix": [],  # Populated by optimizer
            "base_value": base_metrics.get(metric_name, 0),
        }


class StressTestEngine:
    """
    Stress test strategy against historical crisis scenarios.
    """

    SCENARIOS = {
        "2008_financial_crisis": {
            "name": "2008 Financial Crisis",
            "start": "2008-09-01",
            "end": "2009-03-31",
            "description": "Lehman Brothers collapse, global credit freeze",
        },
        "2020_covid_crash": {
            "name": "COVID-19 Crash",
            "start": "2020-02-20",
            "end": "2020-04-30",
            "description": "Fastest 30% decline in S&P 500 history",
        },
        "2022_bear_market": {
            "name": "2022 Bear Market",
            "start": "2022-01-01",
            "end": "2022-12-31",
            "description": "Fed rate hikes, inflation shock",
        },
        "2000_dot_com": {
            "name": "Dot-Com Crash",
            "start": "2000-03-01",
            "end": "2002-10-31",
            "description": "Tech bubble burst, NASDAQ -78%",
        },
    }

    def analyze(
        self,
        equity_curve: pd.Series,
        signals: pd.Series = None,
    ) -> Dict[str, Any]:
        """Compute strategy performance during known crisis periods."""
        results = {}

        for scenario_id, scenario in self.SCENARIOS.items():
            try:
                # Slice equity curve for scenario period
                start = pd.Timestamp(scenario["start"], tz="UTC")
                end = pd.Timestamp(scenario["end"], tz="UTC")

                # Handle timezone-aware vs naive
                if equity_curve.index.tz is None:
                    start = start.tz_localize(None)
                    end = end.tz_localize(None)

                period = equity_curve[
                    (equity_curve.index >= start) & (equity_curve.index <= end)
                ]

                if len(period) < 2:
                    results[scenario_id] = {
                        **scenario,
                        "status": "no_data",
                        "message": "Strategy did not cover this period",
                    }
                    continue

                period_return = (period.iloc[-1] / period.iloc[0] - 1) * 100
                max_dd = ((period - period.expanding().max()) / period.expanding().max()).min() * 100

                results[scenario_id] = {
                    **scenario,
                    "status": "analyzed",
                    "period_return_pct": round(period_return, 2),
                    "max_drawdown_pct": round(max_dd, 2),
                    "survived": period_return > -50,  # Lost less than 50%
                }

            except Exception as e:
                results[scenario_id] = {
                    **scenario,
                    "status": "error",
                    "error": str(e),
                }

        return results


class AdvancedAnalytics:
    """
    Orchestrates all advanced analytics modules.
    """

    def __init__(self):
        self.monte_carlo = MonteCarloEngine(n_simulations=5000)
        self.walk_forward = WalkForwardAnalyzer()
        self.stress_test = StressTestEngine()

    def run_all(
        self,
        equity_curve: pd.Series,
        trades: pd.DataFrame,
        initial_capital: float,
        signals: pd.Series = None,
    ) -> Dict[str, Any]:
        """Run all advanced analytics in parallel."""
        results = {}

        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = {
                executor.submit(
                    self.monte_carlo.run, trades, initial_capital
                ): "monte_carlo",
                executor.submit(
                    self.walk_forward.run, equity_curve
                ): "walk_forward",
                executor.submit(
                    self.stress_test.analyze, equity_curve, signals
                ): "stress_test",
            }

            for future in as_completed(futures):
                name = futures[future]
                try:
                    results[name] = future.result()
                except Exception as e:
                    log.error(f"analytics_{name}_failed", error=str(e))
                    results[name] = {"error": str(e)}

        return results
