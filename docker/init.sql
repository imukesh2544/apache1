-- StratEdge Pro Database Schema
-- TimescaleDB + PostgreSQL

CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS pg_trgm;  -- For strategy search

-- ─── Users & Auth ───────────────────────────────────────────────────
CREATE TABLE users (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email       VARCHAR(255) UNIQUE NOT NULL,
    username    VARCHAR(100) UNIQUE NOT NULL,
    hashed_password TEXT NOT NULL,
    role        VARCHAR(50) DEFAULT 'researcher',   -- admin, researcher, viewer
    is_active   BOOLEAN DEFAULT TRUE,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    updated_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Strategies ─────────────────────────────────────────────────────
CREATE TABLE strategies (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id     UUID REFERENCES users(id) ON DELETE CASCADE,
    name        VARCHAR(255) NOT NULL,
    description TEXT,
    code        TEXT NOT NULL,
    language    VARCHAR(20) DEFAULT 'python',
    tags        TEXT[],
    version     INTEGER DEFAULT 1,
    is_public   BOOLEAN DEFAULT FALSE,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    updated_at  TIMESTAMPTZ DEFAULT NOW()
);

-- Full-text search index
CREATE INDEX strategies_name_trgm ON strategies USING GIN (name gin_trgm_ops);
CREATE INDEX strategies_tags ON strategies USING GIN (tags);

-- Strategy version history
CREATE TABLE strategy_versions (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    strategy_id     UUID REFERENCES strategies(id) ON DELETE CASCADE,
    version         INTEGER NOT NULL,
    code            TEXT NOT NULL,
    change_summary  TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Market Data ────────────────────────────────────────────────────
CREATE TABLE symbols (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    symbol      VARCHAR(50) NOT NULL,
    exchange    VARCHAR(50),
    asset_type  VARCHAR(50),  -- stock, crypto, futures, forex, etc.
    currency    VARCHAR(10) DEFAULT 'USD',
    description TEXT,
    is_active   BOOLEAN DEFAULT TRUE,
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(symbol, exchange)
);

-- TimescaleDB hypertable for OHLCV data
CREATE TABLE ohlcv (
    time        TIMESTAMPTZ NOT NULL,
    symbol_id   UUID REFERENCES symbols(id),
    timeframe   VARCHAR(10) NOT NULL,  -- 1m, 5m, 1h, 1d, etc.
    open        DOUBLE PRECISION,
    high        DOUBLE PRECISION,
    low         DOUBLE PRECISION,
    close       DOUBLE PRECISION,
    volume      DOUBLE PRECISION,
    source      VARCHAR(50)  -- yfinance, binance, csv, etc.
);

SELECT create_hypertable('ohlcv', 'time');

-- Compression policy: compress data older than 7 days
SELECT add_compression_policy('ohlcv', INTERVAL '7 days');

-- Index for fast queries
CREATE INDEX ohlcv_symbol_time ON ohlcv (symbol_id, timeframe, time DESC);

-- ─── Backtests ──────────────────────────────────────────────────────
CREATE TABLE backtests (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id         UUID REFERENCES users(id) ON DELETE CASCADE,
    strategy_id     UUID REFERENCES strategies(id) ON DELETE SET NULL,
    name            VARCHAR(255),
    status          VARCHAR(50) DEFAULT 'pending',  -- pending, running, completed, failed
    celery_task_id  VARCHAR(255),

    -- Configuration
    symbols         TEXT[],
    timeframe       VARCHAR(10),
    start_date      DATE,
    end_date        DATE,
    initial_capital DOUBLE PRECISION DEFAULT 100000,
    commission      DOUBLE PRECISION DEFAULT 0.001,
    slippage        DOUBLE PRECISION DEFAULT 0.0005,
    engine          VARCHAR(50) DEFAULT 'vectorbt',  -- vectorbt, backtrader

    -- Results (JSON blobs for flexibility)
    metrics         JSONB,      -- All computed metrics
    equity_curve    JSONB,      -- {dates: [], values: []}
    drawdown_curve  JSONB,
    trades          JSONB,      -- List of all trades
    monthly_returns JSONB,      -- Heatmap data
    signals         JSONB,      -- Entry/exit points for charting

    -- Advanced analysis
    monte_carlo     JSONB,
    walk_forward    JSONB,
    sensitivity     JSONB,

    error_message   TEXT,
    execution_time  DOUBLE PRECISION,  -- seconds

    created_at      TIMESTAMPTZ DEFAULT NOW(),
    completed_at    TIMESTAMPTZ
);

CREATE INDEX backtests_user_created ON backtests (user_id, created_at DESC);
CREATE INDEX backtests_status ON backtests (status);

-- ─── Reports ─────────────────────────────────────────────────────────
CREATE TABLE reports (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    backtest_id UUID REFERENCES backtests(id) ON DELETE CASCADE,
    format      VARCHAR(20),   -- pdf, html, excel
    file_path   TEXT,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Data Imports ────────────────────────────────────────────────────
CREATE TABLE data_imports (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id     UUID REFERENCES users(id),
    symbol      VARCHAR(50),
    source      VARCHAR(50),
    timeframe   VARCHAR(10),
    start_date  DATE,
    end_date    DATE,
    rows        INTEGER,
    status      VARCHAR(50) DEFAULT 'pending',
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─── Audit Logs ──────────────────────────────────────────────────────
CREATE TABLE audit_logs (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id     UUID REFERENCES users(id),
    action      VARCHAR(100),
    resource    VARCHAR(100),
    resource_id UUID,
    details     JSONB,
    ip_address  INET,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- Convert to hypertable for time-series querying
SELECT create_hypertable('audit_logs', 'created_at');

-- ─── Seed Data ───────────────────────────────────────────────────────
INSERT INTO users (email, username, hashed_password, role)
VALUES ('admin@stratedge.local', 'admin',
        '$2b$12$placeholder_hash_change_immediately', 'admin');
