"""
Report Generator
Produces PDF, HTML, and Excel reports from backtest results.
"""
import os
import json
from pathlib import Path
from datetime import datetime
from typing import Any, Dict, Optional
import structlog

log = structlog.get_logger()


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>StratEdge Pro - Backtest Report</title>
<style>
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; background:#0d0d1a; color:#e0e0e0; padding:40px; }}
  h1 {{ font-size:28px; font-weight:800; margin-bottom:4px; }}
  h1 span {{ color:#7b68ee; }}
  .subtitle {{ color:#666; font-size:13px; margin-bottom:32px; }}
  .section {{ margin-bottom:32px; }}
  .section-title {{ font-size:14px; font-weight:700; text-transform:uppercase;
                    letter-spacing:1px; color:#7b68ee; margin-bottom:16px;
                    padding-bottom:8px; border-bottom:1px solid #2a2a3e; }}
  .metrics-grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; }}
  .metric {{ background:#1a1a2e; border:1px solid #2a2a3e; border-radius:8px; padding:14px; }}
  .metric-label {{ font-size:11px; color:#666; text-transform:uppercase; letter-spacing:.8px; }}
  .metric-value {{ font-size:22px; font-weight:700; margin-top:4px; }}
  .positive {{ color:#26a69a; }}
  .negative {{ color:#ef5350; }}
  .neutral  {{ color:#e0e0e0; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th {{ background:#1a1a2e; color:#888; font-weight:500; padding:10px 12px;
        text-align:left; border-bottom:1px solid #2a2a3e; }}
  td {{ padding:9px 12px; border-bottom:1px solid #1a1a2e; color:#a0aec0; }}
  tr:hover td {{ background:#1a1a2e44; }}
  .verdict {{ padding:14px 18px; border-radius:8px; font-size:13px; font-weight:600; margin-top:12px; }}
  .robust {{ background:#0a2a1a; border:1px solid #26a69a44; color:#26a69a; }}
  .fragile {{ background:#2a0a0a; border:1px solid #ef535044; color:#ef5350; }}
  .footer {{ margin-top:48px; text-align:center; color:#444; font-size:12px; border-top:1px solid #2a2a3e; padding-top:20px; }}
</style>
</head>
<body>
<h1>StratEdge <span>Pro</span> — Backtest Report</h1>
<div class="subtitle">Generated {generated_at} · Strategy: {strategy_name}</div>

<div class="section">
  <div class="section-title">Performance Summary</div>
  <div class="metrics-grid">
    <div class="metric">
      <div class="metric-label">Total Return</div>
      <div class="metric-value {total_return_cls}">{total_return_pct}%</div>
    </div>
    <div class="metric">
      <div class="metric-label">CAGR</div>
      <div class="metric-value {cagr_cls}">{cagr_pct}%</div>
    </div>
    <div class="metric">
      <div class="metric-label">Max Drawdown</div>
      <div class="metric-value negative">{max_drawdown_pct}%</div>
    </div>
    <div class="metric">
      <div class="metric-label">Sharpe Ratio</div>
      <div class="metric-value {sharpe_cls}">{sharpe_ratio}</div>
    </div>
    <div class="metric">
      <div class="metric-label">Sortino Ratio</div>
      <div class="metric-value {sortino_cls}">{sortino_ratio}</div>
    </div>
    <div class="metric">
      <div class="metric-label">Calmar Ratio</div>
      <div class="metric-value {calmar_cls}">{calmar_ratio}</div>
    </div>
    <div class="metric">
      <div class="metric-label">Win Rate</div>
      <div class="metric-value {winrate_cls}">{win_rate_pct}%</div>
    </div>
    <div class="metric">
      <div class="metric-label">Profit Factor</div>
      <div class="metric-value {pf_cls}">{profit_factor}</div>
    </div>
  </div>
</div>

<div class="section">
  <div class="section-title">Risk Metrics</div>
  <table>
    <tr><th>Metric</th><th>Value</th><th>Metric</th><th>Value</th></tr>
    <tr>
      <td>Annual Volatility</td><td>{annual_volatility_pct}%</td>
      <td>VaR (95%)</td><td>{var_95_pct}%</td>
    </tr>
    <tr>
      <td>CVaR (95%)</td><td>{cvar_95_pct}%</td>
      <td>Omega Ratio</td><td>{omega_ratio}</td>
    </tr>
    <tr>
      <td>Avg Drawdown</td><td>{avg_drawdown_pct}%</td>
      <td>Max DD Duration</td><td>{max_drawdown_duration_days} days</td>
    </tr>
    <tr>
      <td>Total Trades</td><td>{total_trades}</td>
      <td>Expectancy</td><td>${expectancy}</td>
    </tr>
    <tr>
      <td>Largest Winner</td><td>${largest_winner}</td>
      <td>Largest Loser</td><td>${largest_loser}</td>
    </tr>
    <tr>
      <td>Max Consec. Wins</td><td>{max_consecutive_wins}</td>
      <td>Max Consec. Losses</td><td>{max_consecutive_losses}</td>
    </tr>
  </table>
</div>

{walk_forward_section}

{monte_carlo_section}

{stress_test_section}

{trades_section}

<div class="footer">
  StratEdge Pro · Institutional-Grade Backtesting Platform · {generated_at}
</div>
</body>
</html>"""


class ReportGenerator:

    def __init__(self, reports_dir: str):
        self.reports_dir = Path(reports_dir)
        self.reports_dir.mkdir(parents=True, exist_ok=True)

    def generate_html(
        self,
        backtest_id: str,
        result: Dict[str, Any],
        strategy_name: str = "Unnamed Strategy",
    ) -> str:
        """Generate HTML report and save to disk. Returns file path."""

        m = result.get("metrics", {})

        def cls(v, good_positive=True):
            if not isinstance(v, (int, float)):
                return "neutral"
            return ("positive" if v > 0 else "negative") if good_positive else \
                   ("negative" if v > 0 else "positive")

        # Walk Forward section
        wf = result.get("walk_forward", {})
        wf_section = ""
        if wf and not wf.get("error"):
            verdict_cls = "robust" if "ROBUST" in (wf.get("verdict") or "") else "fragile"
            rows = "".join(
                f"<tr><td>{w['window']}</td><td>{w['train_start']} → {w['train_end']}</td>"
                f"<td>{w['test_start']} → {w['test_end']}</td>"
                f"<td class='{cls(w['train_return_pct'])}'>{w['train_return_pct']}%</td>"
                f"<td class='{cls(w['test_return_pct'])}'>{w['test_return_pct']}%</td>"
                f"<td>{w['efficiency_ratio']}</td></tr>"
                for w in wf.get("windows", [])
            )
            wf_section = f"""
<div class="section">
  <div class="section-title">Walk-Forward Analysis</div>
  <div class="verdict {verdict_cls}">{wf.get('verdict', '')}</div>
  <table style="margin-top:12px">
    <tr><th>#</th><th>Train Period</th><th>Test Period</th>
        <th>Train Return</th><th>Test Return</th><th>Efficiency</th></tr>
    {rows}
  </table>
</div>"""

        # Monte Carlo section
        mc = result.get("monte_carlo", {})
        mc_section = ""
        if mc and not mc.get("error"):
            mc_section = f"""
<div class="section">
  <div class="section-title">Monte Carlo Simulation ({mc.get('n_simulations', 0):,} runs)</div>
  <table>
    <tr><th>Metric</th><th>Value</th><th>Metric</th><th>Value</th></tr>
    <tr>
      <td>Median Return</td><td>{mc.get('median_return_pct', 0):.1f}%</td>
      <td>5th Pct Return</td><td>{mc.get('p5_return_pct', 0):.1f}%</td>
    </tr>
    <tr>
      <td>95th Pct Return</td><td>{mc.get('p95_return_pct', 0):.1f}%</td>
      <td>Prob. Profitable</td><td>{mc.get('prob_profitable_pct', 0):.1f}%</td>
    </tr>
    <tr>
      <td>Median Max DD</td><td>{mc.get('median_max_dd_pct', 0):.1f}%</td>
      <td>95th Max DD</td><td>{mc.get('p95_max_dd_pct', 0):.1f}%</td>
    </tr>
  </table>
</div>"""

        # Stress Test section
        st = result.get("stress_test", {})
        st_section = ""
        if st:
            st_rows = ""
            for s in st.values():
                if s.get("status") == "analyzed":
                    survived_txt = "✓ Survived" if s.get("survived") else "✗ Failed"
                    survived_cls = "positive" if s.get("survived") else "negative"
                    st_rows += (
                        f"<tr><td>{s['name']}</td><td>{s.get('period_return_pct', 0):.1f}%</td>"
                        f"<td>{s.get('max_drawdown_pct', 0):.1f}%</td>"
                        f"<td class='{survived_cls}'>{survived_txt}</td></tr>"
                    )
            if st_rows:
                st_section = f"""
<div class="section">
  <div class="section-title">Stress Test — Historical Crisis Scenarios</div>
  <table>
    <tr><th>Scenario</th><th>Period Return</th><th>Max Drawdown</th><th>Result</th></tr>
    {st_rows}
  </table>
</div>"""

        # Trades table
        trades = result.get("trades", [])
        trades_section = ""
        if trades:
            trade_rows = ""
            for i, t in enumerate(trades[:50]):
                pnl = t.get("PnL", t.get("pnl", 0)) or 0
                pnl_cls = "positive" if pnl > 0 else "negative"
                trade_rows += (
                    f"<tr><td>{i+1}</td>"
                    f"<td>{t.get('symbol', '—')}</td>"
                    f"<td>{t.get('Direction', '—')}</td>"
                    f"<td>{str(t.get('Entry Timestamp', ''))[:10]}</td>"
                    f"<td>{str(t.get('Exit Timestamp', ''))[:10]}</td>"
                    f"<td class='{pnl_cls}'>${pnl:.2f}</td></tr>"
                )
            trades_section = f"""
<div class="section">
  <div class="section-title">Trade Log (first 50 of {len(trades)})</div>
  <table>
    <tr><th>#</th><th>Symbol</th><th>Direction</th>
        <th>Entry Date</th><th>Exit Date</th><th>P&L</th></tr>
    {trade_rows}
  </table>
</div>"""

        html = HTML_TEMPLATE.format(
            generated_at=datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
            strategy_name=strategy_name,
            total_return_pct=m.get("total_return_pct", 0),
            total_return_cls=cls(m.get("total_return_pct", 0)),
            cagr_pct=m.get("cagr_pct", 0),
            cagr_cls=cls(m.get("cagr_pct", 0)),
            max_drawdown_pct=m.get("max_drawdown_pct", 0),
            sharpe_ratio=m.get("sharpe_ratio", 0),
            sharpe_cls=cls(m.get("sharpe_ratio", 0)),
            sortino_ratio=m.get("sortino_ratio", 0),
            sortino_cls=cls(m.get("sortino_ratio", 0)),
            calmar_ratio=m.get("calmar_ratio", 0),
            calmar_cls=cls(m.get("calmar_ratio", 0)),
            win_rate_pct=m.get("win_rate_pct", 0),
            winrate_cls=cls(m.get("win_rate_pct", 50) - 50),
            profit_factor=m.get("profit_factor", 0),
            pf_cls=cls(m.get("profit_factor", 1) - 1),
            annual_volatility_pct=m.get("annual_volatility_pct", 0),
            var_95_pct=m.get("var_95_pct", 0),
            cvar_95_pct=m.get("cvar_95_pct", 0),
            omega_ratio=m.get("omega_ratio", 0),
            avg_drawdown_pct=m.get("avg_drawdown_pct", 0),
            max_drawdown_duration_days=m.get("max_drawdown_duration_days", 0),
            total_trades=m.get("total_trades", 0),
            expectancy=m.get("expectancy", 0),
            largest_winner=m.get("largest_winner", 0),
            largest_loser=m.get("largest_loser", 0),
            max_consecutive_wins=m.get("max_consecutive_wins", 0),
            max_consecutive_losses=m.get("max_consecutive_losses", 0),
            walk_forward_section=wf_section,
            monte_carlo_section=mc_section,
            stress_test_section=st_section,
            trades_section=trades_section,
        )

        path = self.reports_dir / f"{backtest_id}_report.html"
        path.write_text(html, encoding="utf-8")
        log.info("html_report_generated", path=str(path))
        return str(path)

    def generate_excel(
        self,
        backtest_id: str,
        result: Dict[str, Any],
        strategy_name: str = "Unnamed Strategy",
    ) -> str:
        """Generate Excel report. Returns file path."""
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill, Alignment
            from openpyxl.utils import get_column_letter
        except ImportError:
            raise RuntimeError("openpyxl not installed")

        wb = openpyxl.Workbook()
        m = result.get("metrics", {})

        # ── Sheet 1: Summary ──────────────────────────────────────────
        ws = wb.active
        ws.title = "Summary"

        hdr_fill = PatternFill("solid", fgColor="1A1A2E")
        hdr_font = Font(color="7B68EE", bold=True, size=11)
        val_font = Font(color="E0E0E0", size=11)

        ws["A1"] = "StratEdge Pro — Backtest Report"
        ws["A1"].font = Font(color="7B68EE", bold=True, size=16)
        ws["A2"] = f"Strategy: {strategy_name}"
        ws["A3"] = f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}"

        metrics_data = [
            ("Metric", "Value"),
            ("Total Return %", m.get("total_return_pct")),
            ("CAGR %", m.get("cagr_pct")),
            ("Max Drawdown %", m.get("max_drawdown_pct")),
            ("Sharpe Ratio", m.get("sharpe_ratio")),
            ("Sortino Ratio", m.get("sortino_ratio")),
            ("Calmar Ratio", m.get("calmar_ratio")),
            ("Omega Ratio", m.get("omega_ratio")),
            ("Win Rate %", m.get("win_rate_pct")),
            ("Profit Factor", m.get("profit_factor")),
            ("Total Trades", m.get("total_trades")),
            ("Expectancy $", m.get("expectancy")),
            ("Annual Volatility %", m.get("annual_volatility_pct")),
            ("VaR 95% %", m.get("var_95_pct")),
            ("CVaR 95% %", m.get("cvar_95_pct")),
            ("Final Equity $", m.get("final_equity")),
        ]

        for i, (k, v) in enumerate(metrics_data, start=5):
            ws.cell(i, 1, k).font = hdr_font if i == 5 else val_font
            ws.cell(i, 2, v).font = val_font
        ws.column_dimensions["A"].width = 28
        ws.column_dimensions["B"].width = 18

        # ── Sheet 2: Equity Curve ─────────────────────────────────────
        ec = result.get("equity_curve", {})
        if ec.get("dates"):
            ws2 = wb.create_sheet("Equity Curve")
            ws2["A1"] = "Date"
            ws2["B1"] = "Portfolio Value"
            for i, (d, v) in enumerate(zip(ec["dates"], ec["values"]), start=2):
                ws2.cell(i, 1, d)
                ws2.cell(i, 2, v)

        # ── Sheet 3: Trades ───────────────────────────────────────────
        trades = result.get("trades", [])
        if trades:
            ws3 = wb.create_sheet("Trades")
            headers = ["#", "Symbol", "Direction", "Entry Time", "Exit Time", "P&L"]
            for j, h in enumerate(headers, 1):
                ws3.cell(1, j, h).font = hdr_font
            for i, t in enumerate(trades, 2):
                pnl = t.get("PnL", t.get("pnl", 0)) or 0
                ws3.cell(i, 1, i - 1)
                ws3.cell(i, 2, t.get("symbol", ""))
                ws3.cell(i, 3, t.get("Direction", ""))
                ws3.cell(i, 4, str(t.get("Entry Timestamp", ""))[:19])
                ws3.cell(i, 5, str(t.get("Exit Timestamp", ""))[:19])
                ws3.cell(i, 6, round(pnl, 2))

        path = self.reports_dir / f"{backtest_id}_report.xlsx"
        wb.save(str(path))
        log.info("excel_report_generated", path=str(path))
        return str(path)
