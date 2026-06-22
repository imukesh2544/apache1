# ─────────────────────────────────────────────────────────────────────────────
# StratEdge Pro — Sample Strategy Library
# Each strategy implements generate_signals(df) → DataFrame with 'signal' column
# Signal values: 1 = long, -1 = short, 0 = flat
# ─────────────────────────────────────────────────────────────────────────────


# ── 1. EMA Crossover ─────────────────────────────────────────────────────────
EMA_CROSSOVER = """
import pandas_ta as ta

def generate_signals(df):
    fast = params.get('fast_period', 10)
    slow = params.get('slow_period', 30)

    df['ema_fast'] = ta.ema(df['close'], length=fast)
    df['ema_slow'] = ta.ema(df['close'], length=slow)

    df['signal'] = 0
    df.loc[(df['ema_fast'] > df['ema_slow']) & (df['ema_fast'].shift(1) <= df['ema_slow'].shift(1)), 'signal'] =  1
    df.loc[(df['ema_fast'] < df['ema_slow']) & (df['ema_fast'].shift(1) >= df['ema_slow'].shift(1)), 'signal'] = -1

    return df
"""

# ── 2. RSI Mean Reversion ─────────────────────────────────────────────────────
RSI_MEAN_REVERSION = """
import pandas_ta as ta

def generate_signals(df):
    period     = params.get('rsi_period', 14)
    oversold   = params.get('oversold', 30)
    overbought = params.get('overbought', 70)

    df['rsi']    = ta.rsi(df['close'], length=period)
    df['signal'] = 0

    # Enter long on oversold, exit/short on overbought
    df.loc[df['rsi'] < oversold,   'signal'] =  1
    df.loc[df['rsi'] > overbought, 'signal'] = -1

    return df
"""

# ── 3. MACD + RSI Confluence ──────────────────────────────────────────────────
MACD_RSI_CONFLUENCE = """
import pandas_ta as ta

def generate_signals(df):
    macd_result = ta.macd(df['close'], fast=12, slow=26, signal=9)
    df['macd']        = macd_result['MACD_12_26_9']
    df['macd_signal'] = macd_result['MACDs_12_26_9']
    df['rsi']         = ta.rsi(df['close'], length=14)

    macd_cross_up   = (df['macd'] > df['macd_signal']) & (df['macd'].shift(1) <= df['macd_signal'].shift(1))
    macd_cross_down = (df['macd'] < df['macd_signal']) & (df['macd'].shift(1) >= df['macd_signal'].shift(1))

    df['signal'] = 0
    df.loc[macd_cross_up   & (df['rsi'] > 50), 'signal'] =  1
    df.loc[macd_cross_down & (df['rsi'] < 50), 'signal'] = -1

    return df
"""

# ── 4. Supertrend Trend Following ─────────────────────────────────────────────
SUPERTREND = """
import pandas_ta as ta
import numpy as np

def generate_signals(df):
    length = params.get('atr_period', 10)
    mult   = params.get('multiplier', 3.0)

    st = ta.supertrend(df['high'], df['low'], df['close'], length=length, multiplier=mult)
    dir_col = f'SUPERTd_{length}_{mult}'

    if dir_col not in st.columns:
        df['signal'] = 0
        return df

    df['direction'] = st[dir_col]
    df['signal']    = df['direction'].map({1: 1, -1: -1}).fillna(0)

    # Only signal on direction change
    df['signal'] = df['signal'].where(df['signal'] != df['signal'].shift(1), 0)
    return df
"""

# ── 5. Bollinger Band Mean Reversion ─────────────────────────────────────────
BB_MEAN_REVERSION = """
import pandas_ta as ta

def generate_signals(df):
    period = params.get('period', 20)
    std    = params.get('std', 2.0)

    bb = ta.bbands(df['close'], length=period, std=std)
    df['bb_upper'] = bb[f'BBU_{period}_{std}']
    df['bb_lower'] = bb[f'BBL_{period}_{std}']
    df['bb_mid']   = bb[f'BBM_{period}_{std}']

    df['signal'] = 0
    # Buy at lower band, sell at upper band (mean reversion)
    df.loc[df['close'] <= df['bb_lower'], 'signal'] =  1
    df.loc[df['close'] >= df['bb_upper'], 'signal'] = -1
    # Exit at midline
    long_exit  = (df['signal'].shift(1) == 1)  & (df['close'] >= df['bb_mid'])
    short_exit = (df['signal'].shift(1) == -1) & (df['close'] <= df['bb_mid'])
    df.loc[long_exit | short_exit, 'signal'] = 0

    return df
"""

# ── 6. Dual Momentum (Gary Antonacci) ────────────────────────────────────────
DUAL_MOMENTUM = """
import pandas_ta as ta
import numpy as np

def generate_signals(df):
    lookback = params.get('lookback', 126)  # 6 months

    # Absolute momentum: is asset trending up?
    df['momentum'] = df['close'].pct_change(lookback)

    # Relative strength via ROC vs treasury proxy (simplified)
    df['roc_short'] = df['close'].pct_change(21)   # 1-month
    df['roc_long']  = df['close'].pct_change(252)  # 12-month

    df['signal'] = 0

    # Long only when momentum positive AND recent strength
    long_cond = (df['momentum'] > 0) & (df['roc_short'] > 0)
    df.loc[long_cond, 'signal'] = 1

    # Signal on change only
    df['signal'] = df['signal'].where(df['signal'] != df['signal'].shift(1), 0)
    return df
"""

# ── Strategy metadata ─────────────────────────────────────────────────────────
STRATEGY_LIBRARY = {
    "ema_crossover": {
        "name": "EMA Crossover",
        "description": "Classic trend following using fast/slow EMA crossovers",
        "code": EMA_CROSSOVER,
        "tags": ["trend", "ema", "crossover"],
        "default_params": {"fast_period": 10, "slow_period": 30},
        "recommended_timeframes": ["1h", "4h", "1d"],
        "asset_types": ["stocks", "crypto", "forex"],
    },
    "rsi_mean_reversion": {
        "name": "RSI Mean Reversion",
        "description": "Buy oversold, sell overbought using RSI oscillator",
        "code": RSI_MEAN_REVERSION,
        "tags": ["mean_reversion", "rsi", "oscillator"],
        "default_params": {"rsi_period": 14, "oversold": 30, "overbought": 70},
        "recommended_timeframes": ["15m", "1h", "4h"],
        "asset_types": ["stocks", "crypto"],
    },
    "macd_rsi_confluence": {
        "name": "MACD + RSI Confluence",
        "description": "Enter only when MACD cross and RSI trend agree",
        "code": MACD_RSI_CONFLUENCE,
        "tags": ["trend", "macd", "rsi", "confluence"],
        "default_params": {},
        "recommended_timeframes": ["1h", "4h", "1d"],
        "asset_types": ["stocks", "etfs", "crypto"],
    },
    "supertrend": {
        "name": "Supertrend",
        "description": "ATR-based trend direction indicator for entries",
        "code": SUPERTREND,
        "tags": ["trend", "atr", "supertrend"],
        "default_params": {"atr_period": 10, "multiplier": 3.0},
        "recommended_timeframes": ["4h", "1d"],
        "asset_types": ["stocks", "crypto", "futures"],
    },
    "bb_mean_reversion": {
        "name": "Bollinger Band Mean Reversion",
        "description": "Mean reversion at Bollinger Band extremes",
        "code": BB_MEAN_REVERSION,
        "tags": ["mean_reversion", "bollinger", "volatility"],
        "default_params": {"period": 20, "std": 2.0},
        "recommended_timeframes": ["1h", "4h"],
        "asset_types": ["stocks", "forex"],
    },
    "dual_momentum": {
        "name": "Dual Momentum (Antonacci)",
        "description": "Absolute + relative momentum strategy for long-term investing",
        "code": DUAL_MOMENTUM,
        "tags": ["momentum", "long_term", "etf"],
        "default_params": {"lookback": 126},
        "recommended_timeframes": ["1wk", "1mo"],
        "asset_types": ["etfs", "stocks"],
    },
}
