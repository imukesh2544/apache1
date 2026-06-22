"""
Market Data API Router
Endpoints for fetching, importing, and managing market data.
"""
from fastapi import APIRouter, HTTPException, UploadFile, File
from pydantic import BaseModel
from typing import List, Optional
import pandas as pd
import io

from app.engines.data_loader import DataLoader

router = APIRouter()
loader = DataLoader()


class DataFetchRequest(BaseModel):
    symbols: List[str]
    timeframe: str = "1d"
    start_date: str = "2020-01-01"
    end_date: Optional[str] = None
    source: str = "yfinance"
    force_refresh: bool = False


@router.post("/fetch")
async def fetch_data(req: DataFetchRequest):
    """Fetch and cache market data."""
    try:
        data = loader.load(
            symbols=req.symbols,
            timeframe=req.timeframe,
            start=req.start_date,
            end=req.end_date,
            source=req.source,
            force_refresh=req.force_refresh,
        )
        summary = {
            sym: {
                "rows": len(df),
                "start": str(df.index[0])[:10],
                "end": str(df.index[-1])[:10],
                "latest_close": round(float(df["close"].iloc[-1]), 4),
            }
            for sym, df in data.items()
        }
        return {"fetched": len(data), "symbols": summary}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/preview/{symbol}")
async def preview_data(
    symbol: str,
    timeframe: str = "1d",
    start_date: str = "2023-01-01",
    limit: int = 100,
):
    """Preview recent OHLCV data for a symbol."""
    data = loader.load([symbol], timeframe=timeframe, start=start_date)
    if symbol not in data:
        raise HTTPException(status_code=404, detail=f"No data found for {symbol}")
    df = data[symbol].tail(limit)
    records = df[["open", "high", "low", "close", "volume"]].reset_index()
    records.columns = [str(c) for c in records.columns]
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "rows": len(records),
        "data": records.to_dict(orient="records"),
    }


@router.post("/import/csv")
async def import_csv(
    symbol: str,
    file: UploadFile = File(...),
):
    """Import OHLCV data from a CSV file."""
    try:
        content = await file.read()
        df = pd.read_csv(io.StringIO(content.decode("utf-8")))
        cleaned = loader.load_csv(io.StringIO(content.decode("utf-8")), symbol)
        return {
            "symbol": symbol,
            "rows": len(cleaned),
            "start": str(cleaned.index[0])[:10],
            "end": str(cleaned.index[-1])[:10],
            "columns": list(cleaned.columns),
        }
    except Exception as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/symbols")
async def list_symbols():
    """List all cached symbols."""
    return {"symbols": loader.get_available_symbols()}


@router.get("/sources")
async def list_sources():
    """List supported data sources."""
    return {
        "sources": [
            {"id": "yfinance", "name": "Yahoo Finance", "assets": ["stocks", "etfs", "indices", "forex", "crypto"], "free": True},
            {"id": "binance",  "name": "Binance",       "assets": ["crypto"],                                        "free": True},
            {"id": "csv",      "name": "CSV Upload",    "assets": ["any"],                                           "free": True},
        ]
    }
