"""
Backtests API Router
REST endpoints for submitting and managing backtests.
"""
import uuid
from fastapi import APIRouter, HTTPException, BackgroundTasks, Depends
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Optional
from datetime import date

from app.engines.backtest_tasks import run_backtest
from app.engines.strategy_validator import StrategyValidator

router = APIRouter()


# ─── Schemas ──────────────────────────────────────────────────────────────────

class BacktestRequest(BaseModel):
    strategy_code: str = Field(..., description="Python strategy code")
    strategy_name: Optional[str] = "Unnamed Strategy"
    symbols: List[str] = Field(default=["AAPL"], description="List of ticker symbols")
    timeframe: str = Field(default="1d", description="1m,5m,15m,1h,4h,1d,1wk")
    start_date: str = Field(default="2020-01-01")
    end_date: Optional[str] = None
    initial_capital: float = Field(default=100_000, ge=1000)
    commission: float = Field(default=0.001, ge=0, le=0.1)
    slippage: float = Field(default=0.0005, ge=0, le=0.05)
    engine: str = Field(default="vectorbt")
    position_sizing: str = Field(default="fixed")
    risk_per_trade: float = Field(default=0.02, ge=0.001, le=1.0)
    allow_short: bool = True
    data_source: str = Field(default="yfinance")
    parameters: Optional[Dict[str, Any]] = {}

    class Config:
        json_schema_extra = {
            "example": {
                "strategy_code": """
import pandas_ta as ta

def generate_signals(df):
    df['ema_fast'] = ta.ema(df['close'], length=10)
    df['ema_slow'] = ta.ema(df['close'], length=30)
    df['signal'] = 0
    df.loc[df['ema_fast'] > df['ema_slow'], 'signal'] = 1
    df.loc[df['ema_fast'] < df['ema_slow'], 'signal'] = -1
    return df
""",
                "symbols": ["AAPL", "MSFT"],
                "timeframe": "1d",
                "start_date": "2020-01-01",
                "initial_capital": 100000,
            }
        }


class ValidateRequest(BaseModel):
    code: str


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.post("/validate")
async def validate_strategy(req: ValidateRequest):
    """Validate strategy code without running a backtest."""
    validator = StrategyValidator()
    result = validator.validate(req.code)
    return {
        "is_valid": result.is_valid,
        "errors": result.errors,
        "warnings": result.warnings,
        "info": result.info,
        "detected_indicators": result.detected_indicators,
        "strategy_type": result.strategy_type,
        "has_ml": result.has_ml,
        "estimated_complexity": result.estimated_complexity,
    }


@router.post("/run")
async def submit_backtest(req: BacktestRequest):
    """Submit a backtest for async execution."""
    # Quick validation first
    validator = StrategyValidator()
    validation = validator.validate(req.strategy_code)
    if not validation.is_valid:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Strategy validation failed",
                "errors": validation.errors,
            }
        )

    backtest_id = str(uuid.uuid4())
    config = req.model_dump(exclude={"strategy_code", "strategy_name"})

    # Submit to Celery
    task = run_backtest.apply_async(
        args=[backtest_id, config, req.strategy_code],
        task_id=backtest_id,
        queue="backtest",
    )

    return {
        "backtest_id": backtest_id,
        "task_id": task.id,
        "status": "pending",
        "message": "Backtest submitted. Connect to WebSocket for progress.",
        "ws_url": f"/ws/backtest/{backtest_id}",
    }


@router.get("/{backtest_id}/status")
async def get_backtest_status(backtest_id: str):
    """Get backtest status and results."""
    from celery.result import AsyncResult
    from app.celery_app import celery_app

    result = AsyncResult(backtest_id, app=celery_app)

    if result.state == "PENDING":
        return {"status": "pending", "progress": 0}
    elif result.state == "STARTED":
        return {"status": "running", "progress": 10}
    elif result.state == "SUCCESS":
        data = result.result or {}
        return {
            "status": data.get("status", "completed"),
            "progress": 100,
            "result": data,
        }
    elif result.state == "FAILURE":
        return {"status": "failed", "error": str(result.result)}
    else:
        return {"status": result.state.lower()}


@router.get("/{backtest_id}/result")
async def get_backtest_result(backtest_id: str):
    """Get full backtest result (polls until complete or returns cached)."""
    from celery.result import AsyncResult
    from app.celery_app import celery_app

    result = AsyncResult(backtest_id, app=celery_app)

    if result.state != "SUCCESS":
        raise HTTPException(
            status_code=202,
            detail={"status": result.state, "message": "Backtest not yet complete"}
        )

    data = result.result or {}
    if data.get("status") == "failed":
        raise HTTPException(status_code=422, detail={"error": data.get("error")})

    return data
