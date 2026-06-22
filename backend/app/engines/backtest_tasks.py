"""
Celery Backtest Task
Orchestrates the full backtest pipeline asynchronously.
"""
import json
import time
import structlog
import pandas as pd
from celery import Task
from typing import Any, Dict

from app.celery_app import celery_app
from app.engines.data_loader import DataLoader
from app.engines.strategy_validator import StrategyValidator, StrategyExecutionSandbox
from app.engines.backtest_engine import BacktestEngine, BacktestConfig
from app.engines.analytics_engine import AdvancedAnalytics

log = structlog.get_logger()


class BacktestTask(Task):
    """Custom task with WebSocket progress broadcasting."""

    _data_loader = None
    _validator = None
    _sandbox = None

    @property
    def data_loader(self):
        if self._data_loader is None:
            self._data_loader = DataLoader()
        return self._data_loader

    @property
    def validator(self):
        if self._validator is None:
            self._validator = StrategyValidator()
        return self._validator

    @property
    def sandbox(self):
        if self._sandbox is None:
            self._sandbox = StrategyExecutionSandbox()
        return self._sandbox

    def update_progress(self, task_id: str, step: str, pct: int, message: str):
        """Broadcast progress via Redis pub/sub for WebSocket."""
        import redis
        from app.core.config import settings

        try:
            r = redis.from_url(settings.REDIS_URL)
            r.publish(f"backtest:{task_id}", json.dumps({
                "step": step,
                "progress": pct,
                "message": message,
                "timestamp": time.time(),
            }))
        except Exception as e:
            log.warning("redis_publish_failed", error=str(e))


@celery_app.task(
    bind=True,
    base=BacktestTask,
    name="app.engines.backtest_tasks.run_backtest",
    max_retries=0,
    track_started=True,
)
def run_backtest(self, backtest_id: str, config: Dict, strategy_code: str) -> Dict:
    """
    Main backtest task.

    Args:
        backtest_id: UUID of the backtest record
        config: BacktestConfig dict
        strategy_code: Python strategy code string

    Returns:
        Dict with all results to be stored in DB
    """
    task_id = self.request.id
    log.info("backtest_task_started", backtest_id=backtest_id, task_id=task_id)

    def progress(step: str, pct: int, message: str):
        self.update_progress(backtest_id, step, pct, message)
        log.info("backtest_progress", step=step, pct=pct, message=message)

    try:
        # ── Step 1: Validate Strategy ─────────────────────────────────
        progress("validate", 5, "Validating strategy code...")

        validator = StrategyValidator()
        validation = validator.validate(strategy_code)

        if not validation.is_valid:
            return {
                "status": "failed",
                "error": "Strategy validation failed:\n" + "\n".join(validation.errors),
            }

        # ── Step 2: Load Market Data ──────────────────────────────────
        progress("data", 15, f"Loading {len(config['symbols'])} symbol(s)...")

        loader = DataLoader()
        data = loader.load(
            symbols=config["symbols"],
            timeframe=config.get("timeframe", "1d"),
            start=config["start_date"],
            end=config["end_date"],
            source=config.get("data_source", "yfinance"),
        )

        if not data:
            return {
                "status": "failed",
                "error": "No market data available for the selected symbols/period",
            }

        loaded_symbols = list(data.keys())
        total_bars = sum(len(df) for df in data.values())
        progress("data", 30, f"Loaded {total_bars:,} bars for {loaded_symbols}")

        # ── Step 3: Generate Signals ──────────────────────────────────
        progress("signals", 40, "Running strategy to generate signals...")

        sandbox = StrategyExecutionSandbox()
        all_signals = {}
        all_position_sizes = {}

        for symbol, df in data.items():
            try:
                exec_result = sandbox.execute_strategy(
                    strategy_code, df,
                    parameters=config.get("parameters", {})
                )
                all_signals[symbol] = exec_result["signals"]
                if exec_result.get("position_sizes") is not None:
                    all_position_sizes[symbol] = exec_result["position_sizes"]

            except Exception as e:
                return {
                    "status": "failed",
                    "error": f"Strategy execution error on {symbol}: {str(e)}",
                }

        signal_count = sum((s != 0).sum() for s in all_signals.values())
        progress("signals", 55, f"Generated {signal_count} signal(s)")

        if signal_count == 0:
            return {
                "status": "failed",
                "error": "Strategy generated no signals. Check your entry/exit conditions.",
            }

        # ── Step 4: Run Backtest ──────────────────────────────────────
        progress("backtest", 60, "Running backtest engine...")

        bt_config = BacktestConfig(
            symbols=config["symbols"],
            timeframe=config.get("timeframe", "1d"),
            start_date=config["start_date"],
            end_date=config["end_date"],
            initial_capital=float(config.get("initial_capital", 100_000)),
            commission=float(config.get("commission", 0.001)),
            slippage=float(config.get("slippage", 0.0005)),
            engine=config.get("engine", "vectorbt"),
            position_sizing=config.get("position_sizing", "fixed"),
            risk_per_trade=float(config.get("risk_per_trade", 0.02)),
            allow_short=bool(config.get("allow_short", True)),
        )

        engine = BacktestEngine(bt_config)
        result = engine.run(
            data=data,
            signals=all_signals,
            position_sizes=all_position_sizes or None,
        )

        if result.error:
            return {"status": "failed", "error": result.error}

        progress("backtest", 75, f"Backtest complete — {result.metrics.get('total_trades', 0)} trades")

        # ── Step 5: Advanced Analytics ────────────────────────────────
        progress("analytics", 80, "Running advanced analytics...")

        analytics = AdvancedAnalytics()
        advanced = analytics.run_all(
            equity_curve=result.equity_curve,
            trades=result.trades if result.trades is not None else pd.DataFrame(),
            initial_capital=bt_config.initial_capital,
        )

        progress("analytics", 90, "Analytics complete")

        # ── Step 6: Serialize Results ─────────────────────────────────
        progress("serializing", 95, "Preparing results...")

        # Convert pandas objects to JSON-serializable formats
        equity_json = _series_to_json(result.equity_curve)
        drawdown_json = _series_to_json(result.drawdown_curve)
        trades_json = _df_to_json(result.trades)
        monthly_json = _df_to_json(result.monthly_returns)
        signals_json = _df_to_json(result.signals)

        progress("complete", 100, "Backtest complete!")

        return {
            "status": "completed",
            "metrics": result.metrics,
            "equity_curve": equity_json,
            "drawdown_curve": drawdown_json,
            "trades": trades_json,
            "monthly_returns": monthly_json,
            "signals": signals_json,
            "monte_carlo": advanced.get("monte_carlo", {}),
            "walk_forward": advanced.get("walk_forward", {}),
            "stress_test": advanced.get("stress_test", {}),
            "validation_warnings": validation.warnings,
            "detected_indicators": validation.detected_indicators,
        }

    except Exception as e:
        import traceback
        error_msg = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
        log.error("backtest_task_failed", error=error_msg)
        return {"status": "failed", "error": error_msg}


def _series_to_json(s: pd.Series) -> Dict:
    """Convert pd.Series to JSON-serializable dict."""
    if s is None:
        return {}
    return {
        "dates": [str(idx)[:10] for idx in s.index],
        "values": [round(float(v), 4) if pd.notna(v) else None for v in s.values],
    }


def _df_to_json(df: pd.DataFrame) -> Any:
    """Convert DataFrame to JSON-serializable list of records."""
    if df is None or df.empty:
        return []
    # Handle datetime index
    df_copy = df.copy()
    if hasattr(df_copy.index, "to_pydatetime"):
        df_copy.index = df_copy.index.astype(str)
    return json.loads(df_copy.reset_index().to_json(
        orient="records", date_format="iso", default_handler=str
    ))
