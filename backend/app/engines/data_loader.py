"""
Market Data Loader
Fetches OHLCV data from multiple sources, caches to Parquet via DuckDB.
"""
import os
import hashlib
import structlog
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional, Dict, Any
import duckdb

from app.core.config import settings

log = structlog.get_logger()


class DataLoader:
    """
    Universal market data loader with intelligent caching.
    Sources: yfinance, Binance, CSV, custom feeds.
    Cache: Parquet files indexed by symbol+timeframe+date range.
    """

    TIMEFRAME_MAP = {
        # yfinance intervals
        "1m": "1m", "2m": "2m", "5m": "5m", "15m": "15m", "30m": "30m",
        "1h": "1h", "90m": "90m", "4h": None,  # yf doesn't support 4h
        "1d": "1d", "5d": "5d", "1wk": "1wk", "1mo": "1mo", "3mo": "3mo",
        # Aliases
        "D": "1d", "W": "1wk", "M": "1mo", "H": "1h",
    }

    def __init__(self):
        self.cache_dir = Path(settings.PARQUET_DIR)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._duck = duckdb.connect(str(self.cache_dir / "cache.db"))
        self._init_cache_db()

    def _init_cache_db(self):
        self._duck.execute("""
            CREATE TABLE IF NOT EXISTS cache_index (
                cache_key    VARCHAR PRIMARY KEY,
                symbol       VARCHAR,
                source       VARCHAR,
                timeframe    VARCHAR,
                start_date   DATE,
                end_date     DATE,
                rows         INTEGER,
                file_path    VARCHAR,
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

    def _cache_key(self, symbol: str, timeframe: str,
                   start: str, end: str, source: str) -> str:
        raw = f"{symbol}:{timeframe}:{start}:{end}:{source}"
        return hashlib.md5(raw.encode()).hexdigest()

    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.parquet"

    def _is_cached(self, key: str, max_age_days: int = 1) -> bool:
        row = self._duck.execute(
            "SELECT created_at FROM cache_index WHERE cache_key = ?", [key]
        ).fetchone()
        if not row:
            return False
        age = datetime.now() - row[0]
        return age.days < max_age_days

    def load(
        self,
        symbols: List[str],
        timeframe: str = "1d",
        start: str = "2020-01-01",
        end: Optional[str] = None,
        source: str = "yfinance",
        force_refresh: bool = False,
    ) -> Dict[str, pd.DataFrame]:
        """
        Load OHLCV data for multiple symbols.
        Returns dict: {symbol: DataFrame}
        """
        if end is None:
            end = datetime.now().strftime("%Y-%m-%d")

        result = {}
        for symbol in symbols:
            try:
                df = self._load_single(
                    symbol, timeframe, start, end, source, force_refresh
                )
                if df is not None and not df.empty:
                    result[symbol] = df
                    log.info("data_loaded", symbol=symbol, rows=len(df),
                             timeframe=timeframe)
                else:
                    log.warning("no_data", symbol=symbol, source=source)
            except Exception as e:
                log.error("data_load_error", symbol=symbol, error=str(e))

        return result

    def _load_single(
        self, symbol: str, timeframe: str,
        start: str, end: str, source: str,
        force_refresh: bool,
    ) -> Optional[pd.DataFrame]:

        key = self._cache_key(symbol, timeframe, start, end, source)
        cache_path = self._cache_path(key)

        # Check cache
        if not force_refresh and cache_path.exists() and self._is_cached(key):
            log.debug("cache_hit", symbol=symbol, key=key)
            return pd.read_parquet(cache_path)

        # Fetch from source
        df = self._fetch(symbol, timeframe, start, end, source)
        if df is None or df.empty:
            return None

        # Validate & clean
        df = self._clean(df, symbol)

        # Save to cache
        df.to_parquet(cache_path, compression="snappy", index=True)
        self._duck.execute("""
            INSERT OR REPLACE INTO cache_index
            (cache_key, symbol, source, timeframe, start_date, end_date, rows, file_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, [key, symbol, source, timeframe, start, end, len(df), str(cache_path)])

        return df

    def _fetch(self, symbol: str, timeframe: str,
               start: str, end: str, source: str) -> Optional[pd.DataFrame]:
        if source == "yfinance":
            return self._fetch_yfinance(symbol, timeframe, start, end)
        elif source == "binance":
            return self._fetch_binance(symbol, timeframe, start, end)
        elif source == "csv":
            raise ValueError("For CSV, use load_csv() directly")
        else:
            raise ValueError(f"Unknown source: {source}")

    def _fetch_yfinance(self, symbol: str, timeframe: str,
                         start: str, end: str) -> Optional[pd.DataFrame]:
        try:
            import yfinance as yf

            yf_interval = self.TIMEFRAME_MAP.get(timeframe, timeframe)
            if yf_interval is None:
                # 4h not supported - download 1h and resample
                log.info("resampling_4h", symbol=symbol)
                df_1h = self._fetch_yfinance(symbol, "1h", start, end)
                return self._resample(df_1h, "4h") if df_1h is not None else None

            ticker = yf.Ticker(symbol)
            df = ticker.history(
                start=start,
                end=end,
                interval=yf_interval,
                auto_adjust=True,
                back_adjust=False,
            )

            if df.empty:
                return None

            # Standardize columns
            df.index = pd.to_datetime(df.index, utc=True)
            df.index.name = "datetime"
            df.columns = [c.lower() for c in df.columns]
            return df[["open", "high", "low", "close", "volume"]]

        except Exception as e:
            log.error("yfinance_error", symbol=symbol, error=str(e))
            return None

    def _fetch_binance(self, symbol: str, timeframe: str,
                        start: str, end: str) -> Optional[pd.DataFrame]:
        try:
            from binance.client import Client
            client = Client()

            interval_map = {
                "1m": Client.KLINE_INTERVAL_1MINUTE,
                "5m": Client.KLINE_INTERVAL_5MINUTE,
                "15m": Client.KLINE_INTERVAL_15MINUTE,
                "1h": Client.KLINE_INTERVAL_1HOUR,
                "4h": Client.KLINE_INTERVAL_4HOUR,
                "1d": Client.KLINE_INTERVAL_1DAY,
            }

            interval = interval_map.get(timeframe, Client.KLINE_INTERVAL_1DAY)
            klines = client.get_historical_klines(
                symbol.upper(), interval,
                start_str=start, end_str=end
            )

            df = pd.DataFrame(klines, columns=[
                "datetime", "open", "high", "low", "close", "volume",
                "close_time", "quote_volume", "trades",
                "taker_buy_base", "taker_buy_quote", "ignore"
            ])
            df["datetime"] = pd.to_datetime(df["datetime"], unit="ms", utc=True)
            df.set_index("datetime", inplace=True)
            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = df[col].astype(float)

            return df[["open", "high", "low", "close", "volume"]]

        except Exception as e:
            log.error("binance_error", symbol=symbol, error=str(e))
            return None

    def load_csv(self, file_path: str, symbol: str,
                 datetime_col: str = "datetime") -> pd.DataFrame:
        """Load data from CSV file."""
        df = pd.read_csv(file_path)

        # Auto-detect datetime column
        if datetime_col not in df.columns:
            for col in ["date", "Date", "timestamp", "Timestamp", "time", "Time"]:
                if col in df.columns:
                    datetime_col = col
                    break

        df[datetime_col] = pd.to_datetime(df[datetime_col], utc=True)
        df.set_index(datetime_col, inplace=True)
        df.columns = [c.lower() for c in df.columns]

        required = ["open", "high", "low", "close"]
        missing = [c for c in required if c not in df.columns]
        if missing:
            raise ValueError(f"CSV missing required columns: {missing}")

        if "volume" not in df.columns:
            df["volume"] = 0

        return self._clean(df[["open", "high", "low", "close", "volume"]], symbol)

    def _clean(self, df: pd.DataFrame, symbol: str) -> pd.DataFrame:
        """Clean and validate OHLCV data."""
        # Sort by time
        df = df.sort_index()

        # Remove duplicates
        df = df[~df.index.duplicated(keep="last")]

        # Fill small gaps (forward fill max 3 bars)
        df = df.ffill(limit=3)

        # Drop rows with all NaN OHLC
        df = df.dropna(subset=["open", "high", "low", "close"])

        # Validate OHLC relationships
        invalid = (
            (df["high"] < df["low"]) |
            (df["close"] > df["high"] * 1.5) |
            (df["open"] <= 0)
        )
        if invalid.any():
            log.warning("invalid_ohlcv_rows", symbol=symbol, count=invalid.sum())
            df = df[~invalid]

        # Add useful columns
        df["symbol"] = symbol
        df["returns"] = df["close"].pct_change()
        df["log_returns"] = np.log(df["close"] / df["close"].shift(1))

        return df

    def _resample(self, df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
        """Resample to higher timeframe."""
        rule_map = {
            "4h": "4H", "1d": "1D", "1wk": "1W", "1mo": "1ME",
        }
        rule = rule_map.get(timeframe, timeframe)
        return df.resample(rule).agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        }).dropna()

    def get_available_symbols(self) -> List[str]:
        """List all cached symbols."""
        rows = self._duck.execute(
            "SELECT DISTINCT symbol FROM cache_index ORDER BY symbol"
        ).fetchall()
        return [r[0] for r in rows]
