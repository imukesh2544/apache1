import React, { useState, useEffect, useRef, useCallback } from 'react';
import CodeMirror from '@uiw/react-codemirror';
import { python } from '@codemirror/lang-python';
import { oneDark } from '@codemirror/theme-one-dark';
import Plot from 'react-plotly.js';

// ─── Types ───────────────────────────────────────────────────────────────────

interface BacktestConfig {
  strategy_code: string;
  strategy_name: string;
  symbols: string[];
  timeframe: string;
  start_date: string;
  end_date: string;
  initial_capital: number;
  commission: number;
  slippage: number;
  position_sizing: string;
  risk_per_trade: number;
  allow_short: boolean;
  data_source: string;
}

interface Metrics {
  total_return_pct: number;
  cagr_pct: number;
  max_drawdown_pct: number;
  sharpe_ratio: number;
  sortino_ratio: number;
  calmar_ratio: number;
  omega_ratio: number;
  win_rate_pct: number;
  profit_factor: number;
  total_trades: number;
  expectancy: number;
  annual_volatility_pct: number;
  var_95_pct: number;
  cvar_95_pct: number;
  final_equity: number;
  largest_winner: number;
  largest_loser: number;
  max_consecutive_wins: number;
  max_consecutive_losses: number;
}

interface BacktestResult {
  status: string;
  metrics: Metrics;
  equity_curve: { dates: string[]; values: number[] };
  drawdown_curve: { dates: string[]; values: number[] };
  trades: any[];
  monthly_returns: any[];
  monte_carlo: any;
  walk_forward: any;
  stress_test: any;
  detected_indicators: string[];
}

interface Progress {
  step: string;
  progress: number;
  message: string;
}

// ─── Sample Strategies ───────────────────────────────────────────────────────

const SAMPLE_STRATEGIES = {
  'EMA Crossover': `import pandas_ta as ta

def generate_signals(df):
    """
    EMA Crossover Strategy
    Enter long when fast EMA crosses above slow EMA.
    Enter short when fast EMA crosses below slow EMA.
    """
    fast = params.get('fast_period', 10)
    slow = params.get('slow_period', 30)
    
    df['ema_fast'] = ta.ema(df['close'], length=fast)
    df['ema_slow'] = ta.ema(df['close'], length=slow)
    
    # Crossover signals
    df['cross_up']   = (df['ema_fast'] > df['ema_slow']) & (df['ema_fast'].shift(1) <= df['ema_slow'].shift(1))
    df['cross_down'] = (df['ema_fast'] < df['ema_slow']) & (df['ema_fast'].shift(1) >= df['ema_slow'].shift(1))
    
    df['signal'] = 0
    df.loc[df['cross_up'],   'signal'] = 1
    df.loc[df['cross_down'], 'signal'] = -1
    
    return df
`,

  'RSI Mean Reversion': `import pandas_ta as ta

def generate_signals(df):
    """
    RSI Mean Reversion Strategy
    Buy oversold, sell overbought.
    """
    period     = params.get('rsi_period', 14)
    oversold   = params.get('oversold', 30)
    overbought = params.get('overbought', 70)
    
    df['rsi'] = ta.rsi(df['close'], length=period)
    
    df['signal'] = 0
    df.loc[df['rsi'] < oversold,   'signal'] =  1   # Buy oversold
    df.loc[df['rsi'] > overbought, 'signal'] = -1   # Sell overbought
    
    return df
`,

  'MACD + RSI Combo': `import pandas_ta as ta

def generate_signals(df):
    """
    MACD + RSI Confluence Strategy
    Only trade when both MACD and RSI agree.
    """
    # MACD
    macd = ta.macd(df['close'], fast=12, slow=26, signal=9)
    df['macd']        = macd['MACD_12_26_9']
    df['macd_signal'] = macd['MACDs_12_26_9']
    df['macd_hist']   = macd['MACDh_12_26_9']
    
    # RSI
    df['rsi'] = ta.rsi(df['close'], length=14)
    
    # ATR for volatility filter
    df['atr'] = ta.atr(df['high'], df['low'], df['close'], length=14)
    
    # Signals: MACD cross AND RSI confirmation
    macd_bull = (df['macd'] > df['macd_signal']) & (df['macd'].shift(1) <= df['macd_signal'].shift(1))
    macd_bear = (df['macd'] < df['macd_signal']) & (df['macd'].shift(1) >= df['macd_signal'].shift(1))
    
    rsi_bull = df['rsi'] > 50
    rsi_bear = df['rsi'] < 50
    
    df['signal'] = 0
    df.loc[macd_bull & rsi_bull, 'signal'] =  1
    df.loc[macd_bear & rsi_bear, 'signal'] = -1
    
    return df
`,

  'Bollinger Band Breakout': `import pandas_ta as ta

def generate_signals(df):
    """
    Bollinger Band Breakout + Volume Confirmation
    Enter on band squeeze breakout with above-average volume.
    """
    period = params.get('bb_period', 20)
    std    = params.get('bb_std', 2.0)
    vol_mult = params.get('volume_multiplier', 1.5)
    
    # Bollinger Bands
    bb = ta.bbands(df['close'], length=period, std=std)
    df['bb_upper'] = bb[f'BBU_{period}_{std}']
    df['bb_lower'] = bb[f'BBL_{period}_{std}']
    df['bb_mid']   = bb[f'BBM_{period}_{std}']
    df['bb_width'] = (df['bb_upper'] - df['bb_lower']) / df['bb_mid']
    
    # Volume filter
    df['vol_ma'] = ta.sma(df['volume'], length=20)
    df['vol_high'] = df['volume'] > df['vol_ma'] * vol_mult
    
    # Squeeze: bands are tight relative to recent history
    df['squeeze'] = df['bb_width'] < df['bb_width'].rolling(50).mean() * 0.8
    
    # Breakout signals
    bull_break = (df['close'] > df['bb_upper']) & df['vol_high']
    bear_break = (df['close'] < df['bb_lower']) & df['vol_high']
    
    df['signal'] = 0
    df.loc[bull_break, 'signal'] =  1
    df.loc[bear_break, 'signal'] = -1
    
    return df
`,

  'Supertrend Trend Follow': `import pandas_ta as ta
import numpy as np

def generate_signals(df):
    """
    Supertrend Trend Following Strategy
    Classic trend following with ATR-based stops.
    """
    atr_period = params.get('atr_period', 10)
    multiplier = params.get('multiplier', 3.0)
    
    # Supertrend
    st = ta.supertrend(df['high'], df['low'], df['close'],
                        length=atr_period, multiplier=multiplier)
    
    col_dir = f'SUPERTd_{atr_period}_{multiplier}'
    col_st  = f'SUPERT_{atr_period}_{multiplier}'
    
    if col_dir not in st.columns:
        # Fallback: compute manually
        df['signal'] = 0
        return df
    
    df['supertrend'] = st[col_st]
    df['direction']  = st[col_dir]
    
    # 1 = uptrend (long), -1 = downtrend (short)
    df['signal'] = df['direction'].map({1: 1, -1: -1}).fillna(0)
    
    # Only signal on direction changes
    df['signal'] = df['signal'].where(df['signal'] != df['signal'].shift(1), 0)
    
    return df
`
};

const API_BASE = process.env.REACT_APP_API_URL || 'http://localhost:8000';
const WS_BASE = (process.env.REACT_APP_WS_URL || 'ws://localhost:8000').replace('http', 'ws');

// ─── Metric Card ─────────────────────────────────────────────────────────────

const MetricCard = ({ label, value, format = 'num', positive_good = true }: {
  label: string; value: number | string; format?: string; positive_good?: boolean;
}) => {
  const numVal = typeof value === 'number' ? value : parseFloat(String(value));
  const isPositive = numVal > 0;
  const color = format === 'num' || format === 'pct'
    ? (isPositive === positive_good ? '#26a69a' : '#ef5350')
    : '#fff';

  let display = String(value);
  if (typeof value === 'number') {
    if (format === 'pct') display = `${value.toFixed(2)}%`;
    else if (format === 'currency') display = `$${value.toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
    else if (format === 'ratio') display = value.toFixed(3);
    else display = value.toLocaleString();
  }

  return (
    <div style={{
      background: '#1e1e2e', border: '1px solid #2a2a3e',
      borderRadius: 8, padding: '12px 16px', minWidth: 160,
    }}>
      <div style={{ fontSize: 11, color: '#888', textTransform: 'uppercase', letterSpacing: 1 }}>
        {label}
      </div>
      <div style={{ fontSize: 20, fontWeight: 700, color, marginTop: 4 }}>
        {display}
      </div>
    </div>
  );
};

// ─── Progress Bar ─────────────────────────────────────────────────────────────

const ProgressPanel = ({ progress }: { progress: Progress | null }) => {
  if (!progress) return null;
  const steps = ['validate', 'data', 'signals', 'backtest', 'analytics', 'serializing', 'complete'];
  const currentStep = steps.indexOf(progress.step);

  return (
    <div style={{
      background: '#1a1a2e', border: '1px solid #2a2a3e',
      borderRadius: 12, padding: 20, marginTop: 16,
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 12 }}>
        <span style={{ color: '#a0aec0', fontSize: 14 }}>{progress.message}</span>
        <span style={{ color: '#7b68ee', fontWeight: 700 }}>{progress.progress}%</span>
      </div>

      {/* Progress bar */}
      <div style={{ background: '#2a2a3e', borderRadius: 8, height: 8, overflow: 'hidden' }}>
        <div style={{
          background: 'linear-gradient(90deg, #7b68ee, #26a69a)',
          width: `${progress.progress}%`,
          height: '100%',
          borderRadius: 8,
          transition: 'width 0.3s ease',
        }} />
      </div>

      {/* Steps */}
      <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
        {steps.slice(0, -1).map((step, i) => (
          <div key={step} style={{
            flex: 1, height: 3, borderRadius: 2,
            background: i <= currentStep ? '#7b68ee' : '#2a2a3e',
            transition: 'background 0.3s',
          }} />
        ))}
      </div>
    </div>
  );
};

// ─── Monthly Returns Heatmap ──────────────────────────────────────────────────

const MonthlyHeatmap = ({ data }: { data: any[] }) => {
  if (!data || data.length === 0) return null;

  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                   'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  // Convert to matrix
  const byYear: Record<number, Record<number, number>> = {};
  data.forEach((row: any) => {
    if (!byYear[row.year]) byYear[row.year] = {};
    byYear[row.year][row.month] = row.return;
  });

  const years = Object.keys(byYear).map(Number).sort().reverse();
  const z = years.map(y => months.map((_, mi) => byYear[y][mi + 1] ?? null));

  return (
    <Plot
      data={[{
        type: 'heatmap',
        z,
        x: months,
        y: years.map(String),
        colorscale: [
          [0, '#ef5350'], [0.35, '#ef9a9a'], [0.5, '#1e1e2e'],
          [0.65, '#a5d6a7'], [1, '#26a69a'],
        ],
        zmid: 0,
        text: z.map(row => row.map(v => v !== null ? `${v?.toFixed(1)}%` : 'N/A')),
        hovertemplate: '%{x} %{y}: %{text}<extra></extra>',
        showscale: true,
        colorbar: { ticksuffix: '%', thickness: 15 },
      }]}
      layout={{
        title: { text: 'Monthly Returns (%)', font: { color: '#e0e0e0' } },
        paper_bgcolor: '#1a1a2e',
        plot_bgcolor: '#1a1a2e',
        font: { color: '#a0aec0' },
        margin: { t: 40, b: 40, l: 50, r: 80 },
        height: 300,
      }}
      config={{ displayModeBar: false, responsive: true }}
      style={{ width: '100%' }}
    />
  );
};

// ─── Main App ─────────────────────────────────────────────────────────────────

export default function App() {
  const [code, setCode] = useState(SAMPLE_STRATEGIES['EMA Crossover']);
  const [selectedTemplate, setSelectedTemplate] = useState('EMA Crossover');
  const [activeTab, setActiveTab] = useState<'editor' | 'results' | 'advanced' | 'trades'>('editor');
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [validation, setValidation] = useState<any>(null);
  const wsRef = useRef<WebSocket | null>(null);

  // Config
  const [symbols, setSymbols] = useState('AAPL');
  const [timeframe, setTimeframe] = useState('1d');
  const [startDate, setStartDate] = useState('2020-01-01');
  const [endDate, setEndDate] = useState('2024-01-01');
  const [capital, setCapital] = useState(100000);
  const [commission, setCommission] = useState(0.001);
  const [positionSizing, setPositionSizing] = useState('fixed');
  const [allowShort, setAllowShort] = useState(true);

  // Auto-validate on code change (debounced)
  useEffect(() => {
    const timer = setTimeout(async () => {
      if (!code.trim()) return;
      try {
        const res = await fetch(`${API_BASE}/api/backtests/validate`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code }),
        });
        const data = await res.json();
        setValidation(data);
      } catch { /* API not available */ }
    }, 800);
    return () => clearTimeout(timer);
  }, [code]);

  const runBacktest = useCallback(async () => {
    setIsRunning(true);
    setError(null);
    setResult(null);
    setProgress({ step: 'validate', progress: 2, message: 'Submitting backtest...' });

    try {
      const payload: BacktestConfig = {
        strategy_code: code,
        strategy_name: selectedTemplate,
        symbols: symbols.split(',').map(s => s.trim().toUpperCase()),
        timeframe,
        start_date: startDate,
        end_date: endDate,
        initial_capital: capital,
        commission,
        slippage: 0.0005,
        position_sizing: positionSizing,
        risk_per_trade: 0.02,
        allow_short: allowShort,
        data_source: 'yfinance',
      };

      const res = await fetch(`${API_BASE}/api/backtests/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail?.message || JSON.stringify(err.detail) || 'Backtest failed');
      }

      const { backtest_id } = await res.json();

      // Connect WebSocket for progress
      const ws = new WebSocket(`${WS_BASE}/ws/backtest/${backtest_id}`);
      wsRef.current = ws;

      ws.onmessage = (e) => {
        const data = JSON.parse(e.data);
        setProgress(data);

        if (data.progress >= 100 || data.step === 'complete') {
          // Fetch result
          fetchResult(backtest_id);
        }
      };

      ws.onerror = () => {
        // Fallback: poll
        pollResult(backtest_id);
      };

    } catch (e: any) {
      setError(e.message);
      setIsRunning(false);
      setProgress(null);
    }
  }, [code, symbols, timeframe, startDate, endDate, capital, commission,
      positionSizing, allowShort, selectedTemplate]);

  const fetchResult = async (backtest_id: string) => {
    try {
      const res = await fetch(`${API_BASE}/api/backtests/${backtest_id}/result`);
      const data = await res.json();
      setResult(data);
      setActiveTab('results');
    } catch (e: any) {
      setError(e.message);
    } finally {
      setIsRunning(false);
    }
  };

  const pollResult = (backtest_id: string) => {
    const interval = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/backtests/${backtest_id}/status`);
        const data = await res.json();
        setProgress({ step: data.status, progress: data.progress || 50, message: data.status });
        if (data.status === 'completed') {
          clearInterval(interval);
          setResult(data.result);
          setActiveTab('results');
          setIsRunning(false);
        }
      } catch { clearInterval(interval); setIsRunning(false); }
    }, 2000);
  };

  const m = result?.metrics;

  // ─── UI ────────────────────────────────────────────────────────────

  return (
    <div style={{
      minHeight: '100vh', background: '#0d0d1a',
      color: '#e0e0e0', fontFamily: "'Inter', -apple-system, sans-serif",
    }}>
      {/* Header */}
      <div style={{
        background: '#111127', borderBottom: '1px solid #2a2a3e',
        padding: '0 24px', display: 'flex', alignItems: 'center',
        height: 56, gap: 24,
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ fontSize: 22 }}>⚡</span>
          <span style={{ fontWeight: 800, fontSize: 18, letterSpacing: -0.5 }}>
            StratEdge <span style={{ color: '#7b68ee' }}>Pro</span>
          </span>
        </div>
        <span style={{ color: '#444', fontSize: 20 }}>|</span>
        <span style={{ color: '#888', fontSize: 13 }}>Trading Research & Backtesting Platform</span>

        <div style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          {['editor', 'results', 'trades', 'advanced'].map(tab => (
            <button key={tab}
              onClick={() => setActiveTab(tab as any)}
              style={{
                background: activeTab === tab ? '#7b68ee22' : 'transparent',
                border: `1px solid ${activeTab === tab ? '#7b68ee' : '#333'}`,
                color: activeTab === tab ? '#7b68ee' : '#888',
                borderRadius: 6, padding: '6px 14px', cursor: 'pointer',
                fontSize: 13, fontWeight: 500, textTransform: 'capitalize',
              }}
            >{tab}</button>
          ))}
        </div>
      </div>

      <div style={{ display: 'flex', height: 'calc(100vh - 56px)' }}>
        {/* ── Left Panel: Config ──────────────────────────────────── */}
        <div style={{
          width: 260, background: '#111127', borderRight: '1px solid #2a2a3e',
          padding: '16px 12px', overflowY: 'auto', flexShrink: 0,
        }}>
          <div style={{ fontSize: 11, color: '#666', textTransform: 'uppercase',
                        letterSpacing: 1, marginBottom: 12 }}>Configuration</div>

          {/* Template picker */}
          <label style={labelStyle}>Strategy Template</label>
          <select
            value={selectedTemplate}
            onChange={e => { setSelectedTemplate(e.target.value); setCode(SAMPLE_STRATEGIES[e.target.value as keyof typeof SAMPLE_STRATEGIES]); }}
            style={selectStyle}
          >
            {Object.keys(SAMPLE_STRATEGIES).map(k => <option key={k}>{k}</option>)}
          </select>

          <label style={labelStyle}>Symbols (comma-separated)</label>
          <input value={symbols} onChange={e => setSymbols(e.target.value)} style={inputStyle} placeholder="AAPL,MSFT" />

          <label style={labelStyle}>Timeframe</label>
          <select value={timeframe} onChange={e => setTimeframe(e.target.value)} style={selectStyle}>
            {['1m','5m','15m','30m','1h','4h','1d','1wk','1mo'].map(tf => (
              <option key={tf} value={tf}>{tf}</option>
            ))}
          </select>

          <label style={labelStyle}>Start Date</label>
          <input type="date" value={startDate} onChange={e => setStartDate(e.target.value)} style={inputStyle} />

          <label style={labelStyle}>End Date</label>
          <input type="date" value={endDate} onChange={e => setEndDate(e.target.value)} style={inputStyle} />

          <label style={labelStyle}>Initial Capital ($)</label>
          <input type="number" value={capital} onChange={e => setCapital(+e.target.value)} style={inputStyle} />

          <label style={labelStyle}>Commission (e.g. 0.001 = 0.1%)</label>
          <input type="number" value={commission} step="0.0001" onChange={e => setCommission(+e.target.value)} style={inputStyle} />

          <label style={labelStyle}>Position Sizing</label>
          <select value={positionSizing} onChange={e => setPositionSizing(e.target.value)} style={selectStyle}>
            {['fixed','percent','kelly','atr'].map(s => <option key={s}>{s}</option>)}
          </select>

          <div style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '12px 0' }}>
            <input type="checkbox" id="short" checked={allowShort}
              onChange={e => setAllowShort(e.target.checked)} />
            <label htmlFor="short" style={{ color: '#a0aec0', fontSize: 13 }}>Allow Short</label>
          </div>

          {/* Validation status */}
          {validation && (
            <div style={{
              background: validation.is_valid ? '#0a2a1a' : '#2a0a0a',
              border: `1px solid ${validation.is_valid ? '#26a69a44' : '#ef535044'}`,
              borderRadius: 8, padding: 10, marginTop: 8,
            }}>
              <div style={{ fontSize: 12, fontWeight: 600,
                            color: validation.is_valid ? '#26a69a' : '#ef5350' }}>
                {validation.is_valid ? '✓ Strategy Valid' : '✗ Validation Failed'}
              </div>
              {validation.errors?.map((e: string, i: number) => (
                <div key={i} style={{ fontSize: 11, color: '#ef9a9a', marginTop: 4 }}>{e}</div>
              ))}
              {validation.detected_indicators?.length > 0 && (
                <div style={{ fontSize: 11, color: '#7b68ee', marginTop: 4 }}>
                  📊 {validation.detected_indicators.join(', ')}
                </div>
              )}
            </div>
          )}

          {/* Run button */}
          <button
            onClick={runBacktest}
            disabled={isRunning}
            style={{
              width: '100%', marginTop: 16,
              background: isRunning ? '#333' : 'linear-gradient(135deg, #7b68ee, #6a5acd)',
              color: '#fff', border: 'none', borderRadius: 8,
              padding: '12px 0', fontSize: 15, fontWeight: 700,
              cursor: isRunning ? 'not-allowed' : 'pointer',
              transition: 'all 0.2s',
            }}
          >
            {isRunning ? '⏳ Running...' : '▶ Run Backtest'}
          </button>
        </div>

        {/* ── Main Content ──────────────────────────────────────────── */}
        <div style={{ flex: 1, overflowY: 'auto', padding: 20 }}>

          {/* ── Editor Tab ── */}
          {activeTab === 'editor' && (
            <div>
              <div style={{ marginBottom: 12, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div style={{ fontSize: 16, fontWeight: 600 }}>Strategy Editor</div>
                <div style={{ fontSize: 12, color: '#666' }}>
                  Python · pandas_ta, numpy, pandas available
                </div>
              </div>

              <div style={{ borderRadius: 10, overflow: 'hidden', border: '1px solid #2a2a3e' }}>
                <CodeMirror
                  value={code}
                  height="calc(100vh - 200px)"
                  extensions={[python()]}
                  theme={oneDark}
                  onChange={setCode}
                  basicSetup={{
                    lineNumbers: true,
                    foldGutter: true,
                    bracketMatching: true,
                    autocompletion: true,
                    indentOnInput: true,
                  }}
                />
              </div>

              {progress && <ProgressPanel progress={progress} />}
              {error && (
                <div style={{
                  marginTop: 16, background: '#2a0a0a', border: '1px solid #ef5350',
                  borderRadius: 8, padding: 16, fontFamily: 'monospace', fontSize: 13,
                  color: '#ef9a9a', whiteSpace: 'pre-wrap',
                }}>
                  ❌ {error}
                </div>
              )}
            </div>
          )}

          {/* ── Results Tab ── */}
          {activeTab === 'results' && result && m && (
            <div>
              {/* Key Metrics Grid */}
              <div style={{ marginBottom: 20 }}>
                <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 12 }}>
                  Performance Summary
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                  <MetricCard label="Total Return" value={m.total_return_pct} format="pct" />
                  <MetricCard label="CAGR" value={m.cagr_pct} format="pct" />
                  <MetricCard label="Max Drawdown" value={m.max_drawdown_pct} format="pct" positive_good={false} />
                  <MetricCard label="Sharpe Ratio" value={m.sharpe_ratio} format="ratio" />
                  <MetricCard label="Sortino Ratio" value={m.sortino_ratio} format="ratio" />
                  <MetricCard label="Calmar Ratio" value={m.calmar_ratio} format="ratio" />
                  <MetricCard label="Win Rate" value={m.win_rate_pct} format="pct" />
                  <MetricCard label="Profit Factor" value={m.profit_factor} format="ratio" />
                  <MetricCard label="Total Trades" value={m.total_trades} format="num" />
                  <MetricCard label="Expectancy" value={m.expectancy} format="currency" />
                  <MetricCard label="Annual Vol" value={m.annual_volatility_pct} format="pct" positive_good={false} />
                  <MetricCard label="Final Equity" value={m.final_equity} format="currency" />
                </div>
              </div>

              {/* Equity Curve */}
              {result.equity_curve?.dates && (
                <Plot
                  data={[{
                    type: 'scatter', mode: 'lines',
                    x: result.equity_curve.dates,
                    y: result.equity_curve.values,
                    name: 'Portfolio',
                    line: { color: '#7b68ee', width: 2 },
                    fill: 'tozeroy',
                    fillcolor: '#7b68ee11',
                  }]}
                  layout={{
                    title: { text: 'Equity Curve', font: { color: '#e0e0e0' } },
                    paper_bgcolor: '#1a1a2e', plot_bgcolor: '#1a1a2e',
                    font: { color: '#a0aec0' },
                    xaxis: { gridcolor: '#2a2a3e', showgrid: true },
                    yaxis: { gridcolor: '#2a2a3e', showgrid: true, tickprefix: '$' },
                    margin: { t: 40, b: 40, l: 70, r: 20 },
                    height: 300,
                    hovermode: 'x unified',
                  }}
                  config={{ displayModeBar: true, responsive: true }}
                  style={{ width: '100%', marginBottom: 20 }}
                />
              )}

              {/* Drawdown */}
              {result.drawdown_curve?.dates && (
                <Plot
                  data={[{
                    type: 'scatter', mode: 'lines',
                    x: result.drawdown_curve.dates,
                    y: result.drawdown_curve.values,
                    name: 'Drawdown',
                    line: { color: '#ef5350', width: 1.5 },
                    fill: 'tozeroy',
                    fillcolor: '#ef535022',
                  }]}
                  layout={{
                    title: { text: 'Drawdown (%)', font: { color: '#e0e0e0' } },
                    paper_bgcolor: '#1a1a2e', plot_bgcolor: '#1a1a2e',
                    font: { color: '#a0aec0' },
                    xaxis: { gridcolor: '#2a2a3e' },
                    yaxis: { gridcolor: '#2a2a3e', ticksuffix: '%' },
                    margin: { t: 40, b: 40, l: 60, r: 20 },
                    height: 200,
                  }}
                  config={{ displayModeBar: false, responsive: true }}
                  style={{ width: '100%', marginBottom: 20 }}
                />
              )}

              {/* Monthly Heatmap */}
              {result.monthly_returns && result.monthly_returns.length > 0 && (
                <MonthlyHeatmap data={result.monthly_returns} />
              )}

              {/* Risk Metrics */}
              <div style={{
                display: 'grid', gridTemplateColumns: '1fr 1fr',
                gap: 20, marginTop: 20,
              }}>
                <div style={{ background: '#1a1a2e', border: '1px solid #2a2a3e', borderRadius: 10, padding: 16 }}>
                  <div style={{ fontWeight: 600, marginBottom: 12, color: '#a0aec0', fontSize: 13 }}>
                    RISK METRICS
                  </div>
                  {[
                    ['VaR (95%)', m.var_95_pct, 'pct'],
                    ['CVaR (95%)', m.cvar_95_pct, 'pct'],
                    ['Omega Ratio', m.omega_ratio, 'ratio'],
                    ['Annual Volatility', m.annual_volatility_pct, 'pct'],
                  ].map(([label, val, fmt]) => (
                    <div key={String(label)} style={{ display: 'flex', justifyContent: 'space-between',
                                       padding: '6px 0', borderBottom: '1px solid #2a2a3e' }}>
                      <span style={{ color: '#888', fontSize: 13 }}>{String(label)}</span>
                      <span style={{ color: '#e0e0e0', fontWeight: 600 }}>
                        {fmt === 'pct' ? `${(val as number).toFixed(2)}%` : (val as number).toFixed(3)}
                      </span>
                    </div>
                  ))}
                </div>

                <div style={{ background: '#1a1a2e', border: '1px solid #2a2a3e', borderRadius: 10, padding: 16 }}>
                  <div style={{ fontWeight: 600, marginBottom: 12, color: '#a0aec0', fontSize: 13 }}>
                    TRADE STATISTICS
                  </div>
                  {[
                    ['Largest Winner', `$${m.largest_winner?.toLocaleString()}`],
                    ['Largest Loser', `$${m.largest_loser?.toLocaleString()}`],
                    ['Max Consec. Wins', m.max_consecutive_wins],
                    ['Max Consec. Losses', m.max_consecutive_losses],
                  ].map(([label, val]) => (
                    <div key={String(label)} style={{ display: 'flex', justifyContent: 'space-between',
                                       padding: '6px 0', borderBottom: '1px solid #2a2a3e' }}>
                      <span style={{ color: '#888', fontSize: 13 }}>{String(label)}</span>
                      <span style={{ color: '#e0e0e0', fontWeight: 600 }}>{String(val)}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* ── Trades Tab ── */}
          {activeTab === 'trades' && result?.trades && (
            <div>
              <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 16 }}>
                Trade Log ({result.trades.length} trades)
              </div>
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                  <thead>
                    <tr style={{ background: '#1a1a2e', color: '#888' }}>
                      {['#', 'Symbol', 'Direction', 'Entry Time', 'Exit Time', 'P&L', 'Return%', 'Bars'].map(h => (
                        <th key={h} style={{ padding: '10px 12px', textAlign: 'left',
                                             borderBottom: '1px solid #2a2a3e', fontWeight: 500 }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {result.trades.slice(0, 200).map((t: any, i: number) => {
                      const pnl = t.PnL ?? t.pnl ?? 0;
                      const isWin = pnl > 0;
                      return (
                        <tr key={i} style={{ borderBottom: '1px solid #1a1a2e' }}>
                          <td style={tdStyle}>{i + 1}</td>
                          <td style={tdStyle}>{t.symbol || t.Symbol || '—'}</td>
                          <td style={{ ...tdStyle, color: t.Direction === 'Long' ? '#26a69a' : '#ef5350' }}>
                            {t.Direction || '—'}
                          </td>
                          <td style={tdStyle}>{String(t['Entry Timestamp'] || '').slice(0, 19)}</td>
                          <td style={tdStyle}>{String(t['Exit Timestamp'] || '').slice(0, 19)}</td>
                          <td style={{ ...tdStyle, color: isWin ? '#26a69a' : '#ef5350', fontWeight: 600 }}>
                            {isWin ? '+' : ''}{pnl.toFixed(2)}
                          </td>
                          <td style={{ ...tdStyle, color: isWin ? '#26a69a' : '#ef5350' }}>
                            {((t['Return'] ?? 0) * 100).toFixed(2)}%
                          </td>
                          <td style={tdStyle}>{t['Duration'] ?? '—'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                {result.trades.length > 200 && (
                  <div style={{ color: '#666', padding: 12, textAlign: 'center', fontSize: 13 }}>
                    Showing first 200 of {result.trades.length} trades
                  </div>
                )}
              </div>
            </div>
          )}

          {/* ── Advanced Tab ── */}
          {activeTab === 'advanced' && result && (
            <div>
              <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 20 }}>Advanced Analytics</div>

              {/* Monte Carlo */}
              {result.monte_carlo && !result.monte_carlo.error && (
                <div style={{ background: '#1a1a2e', border: '1px solid #2a2a3e',
                              borderRadius: 10, padding: 20, marginBottom: 20 }}>
                  <div style={{ fontWeight: 600, marginBottom: 16, color: '#7b68ee' }}>
                    🎲 Monte Carlo Simulation ({result.monte_carlo.n_simulations?.toLocaleString()} runs)
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, marginBottom: 16 }}>
                    {[
                      ['Median Return', `${result.monte_carlo.median_return_pct?.toFixed(1)}%`],
                      ['5th Percentile', `${result.monte_carlo.p5_return_pct?.toFixed(1)}%`],
                      ['95th Percentile', `${result.monte_carlo.p95_return_pct?.toFixed(1)}%`],
                      ['Prob. Profitable', `${result.monte_carlo.prob_profitable_pct?.toFixed(1)}%`],
                      ['Median Max DD', `${result.monte_carlo.median_max_dd_pct?.toFixed(1)}%`],
                      ['95th Max DD', `${result.monte_carlo.p95_max_dd_pct?.toFixed(1)}%`],
                    ].map(([label, val]) => (
                      <div key={label} style={{
                        background: '#111127', borderRadius: 8, padding: '10px 14px',
                        border: '1px solid #2a2a3e', minWidth: 130,
                      }}>
                        <div style={{ fontSize: 11, color: '#666', textTransform: 'uppercase' }}>{label}</div>
                        <div style={{ fontSize: 18, fontWeight: 700, marginTop: 4 }}>{val}</div>
                      </div>
                    ))}
                  </div>

                  {/* MC curves */}
                  {result.monte_carlo.percentile_curves && (
                    <Plot
                      data={[
                        { x: result.monte_carlo.x_axis, y: result.monte_carlo.percentile_curves.p95,
                          name: 'P95', line: { color: '#26a69a', width: 1 }, type: 'scatter', mode: 'lines' },
                        { x: result.monte_carlo.x_axis, y: result.monte_carlo.percentile_curves.p75,
                          name: 'P75', line: { color: '#81c784', width: 1, dash: 'dot' }, type: 'scatter', mode: 'lines' },
                        { x: result.monte_carlo.x_axis, y: result.monte_carlo.percentile_curves.p50,
                          name: 'Median', line: { color: '#fff', width: 2 }, type: 'scatter', mode: 'lines' },
                        { x: result.monte_carlo.x_axis, y: result.monte_carlo.percentile_curves.p25,
                          name: 'P25', line: { color: '#e57373', width: 1, dash: 'dot' }, type: 'scatter', mode: 'lines' },
                        { x: result.monte_carlo.x_axis, y: result.monte_carlo.percentile_curves.p5,
                          name: 'P5', line: { color: '#ef5350', width: 1 }, type: 'scatter', mode: 'lines' },
                      ]}
                      layout={{
                        title: { text: 'Simulated Equity Paths', font: { color: '#e0e0e0' } },
                        paper_bgcolor: '#111127', plot_bgcolor: '#111127',
                        font: { color: '#a0aec0' },
                        xaxis: { gridcolor: '#2a2a3e', title: 'Trade #' },
                        yaxis: { gridcolor: '#2a2a3e', tickprefix: '$' },
                        margin: { t: 40, b: 40, l: 70, r: 20 },
                        height: 300,
                      }}
                      config={{ displayModeBar: false, responsive: true }}
                      style={{ width: '100%' }}
                    />
                  )}
                </div>
              )}

              {/* Walk Forward */}
              {result.walk_forward && !result.walk_forward.error && (
                <div style={{ background: '#1a1a2e', border: '1px solid #2a2a3e',
                              borderRadius: 10, padding: 20, marginBottom: 20 }}>
                  <div style={{ fontWeight: 600, marginBottom: 8, color: '#7b68ee' }}>
                    📈 Walk-Forward Analysis
                  </div>
                  <div style={{
                    background: result.walk_forward.verdict?.includes('ROBUST') ? '#0a2a1a' : '#2a1a0a',
                    border: `1px solid ${result.walk_forward.verdict?.includes('ROBUST') ? '#26a69a44' : '#ef970044'}`,
                    borderRadius: 8, padding: 12, marginBottom: 16, fontSize: 13,
                    color: result.walk_forward.verdict?.includes('ROBUST') ? '#26a69a' : '#ffa726',
                  }}>
                    {result.walk_forward.verdict}
                  </div>
                  <div style={{ overflowX: 'auto' }}>
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                      <thead>
                        <tr style={{ background: '#111127', color: '#666' }}>
                          {['Window', 'Train Period', 'Test Period', 'Train Return', 'Test Return', 'Efficiency'].map(h => (
                            <th key={h} style={{ padding: '8px 10px', textAlign: 'left', borderBottom: '1px solid #2a2a3e' }}>{h}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {result.walk_forward.windows?.map((w: any) => (
                          <tr key={w.window} style={{ borderBottom: '1px solid #1a1a2e' }}>
                            <td style={tdStyle}>{w.window}</td>
                            <td style={tdStyle}>{w.train_start} → {w.train_end}</td>
                            <td style={tdStyle}>{w.test_start} → {w.test_end}</td>
                            <td style={{ ...tdStyle, color: w.train_return_pct > 0 ? '#26a69a' : '#ef5350' }}>
                              {w.train_return_pct?.toFixed(1)}%
                            </td>
                            <td style={{ ...tdStyle, color: w.test_return_pct > 0 ? '#26a69a' : '#ef5350', fontWeight: 700 }}>
                              {w.test_return_pct?.toFixed(1)}%
                            </td>
                            <td style={tdStyle}>{w.efficiency_ratio?.toFixed(2)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Stress Test */}
              {result.stress_test && (
                <div style={{ background: '#1a1a2e', border: '1px solid #2a2a3e',
                              borderRadius: 10, padding: 20 }}>
                  <div style={{ fontWeight: 600, marginBottom: 16, color: '#7b68ee' }}>
                    🔴 Stress Test — Historical Crisis Scenarios
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                    {Object.values(result.stress_test).map((s: any) => (
                      <div key={s.name} style={{
                        background: '#111127', borderRadius: 8, padding: 14,
                        border: `1px solid ${s.status === 'analyzed' && s.survived ? '#26a69a44' : '#ef535044'}`,
                      }}>
                        <div style={{ fontWeight: 600, marginBottom: 6 }}>{s.name}</div>
                        <div style={{ fontSize: 12, color: '#666', marginBottom: 8 }}>{s.description}</div>
                        {s.status === 'analyzed' ? (
                          <div style={{ display: 'flex', gap: 16 }}>
                            <div>
                              <div style={{ fontSize: 11, color: '#666' }}>Period Return</div>
                              <div style={{ color: s.period_return_pct > 0 ? '#26a69a' : '#ef5350', fontWeight: 700 }}>
                                {s.period_return_pct?.toFixed(1)}%
                              </div>
                            </div>
                            <div>
                              <div style={{ fontSize: 11, color: '#666' }}>Max Drawdown</div>
                              <div style={{ color: '#ef5350', fontWeight: 700 }}>
                                {s.max_drawdown_pct?.toFixed(1)}%
                              </div>
                            </div>
                            <div style={{ fontSize: 11, padding: '2px 8px', borderRadius: 4, alignSelf: 'flex-end',
                                          background: s.survived ? '#0a2a1a' : '#2a0a0a',
                                          color: s.survived ? '#26a69a' : '#ef5350' }}>
                              {s.survived ? 'SURVIVED' : 'FAILED'}
                            </div>
                          </div>
                        ) : (
                          <div style={{ fontSize: 12, color: '#666' }}>
                            {s.message || 'No data for this period'}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* ── Empty State ── */}
          {!result && !isRunning && activeTab !== 'editor' && (
            <div style={{ textAlign: 'center', padding: '80px 20px', color: '#555' }}>
              <div style={{ fontSize: 48, marginBottom: 16 }}>📊</div>
              <div style={{ fontSize: 18, fontWeight: 600, marginBottom: 8 }}>No Results Yet</div>
              <div style={{ fontSize: 14 }}>Configure your strategy in the Editor tab and click Run Backtest</div>
            </div>
          )}

          {isRunning && progress && activeTab !== 'editor' && (
            <div style={{ padding: 40 }}>
              <ProgressPanel progress={progress} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── Styles ───────────────────────────────────────────────────────────────────

const labelStyle: React.CSSProperties = {
  display: 'block', fontSize: 11, color: '#666',
  textTransform: 'uppercase', letterSpacing: 0.8,
  marginBottom: 4, marginTop: 10,
};

const inputStyle: React.CSSProperties = {
  width: '100%', background: '#1a1a2e', border: '1px solid #2a2a3e',
  borderRadius: 6, padding: '7px 10px', color: '#e0e0e0',
  fontSize: 13, boxSizing: 'border-box',
};

const selectStyle: React.CSSProperties = {
  ...inputStyle,
  cursor: 'pointer',
};

const tdStyle: React.CSSProperties = {
  padding: '8px 12px', color: '#a0aec0', borderBottom: '1px solid #1a1a2e',
};
