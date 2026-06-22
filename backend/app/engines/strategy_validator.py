"""
Strategy Validator & Sandbox
Safely validates user-submitted Python trading strategy code.
Uses AST analysis + restricted execution environment.
"""
import ast
import re
import textwrap
import traceback
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


# ─── Allowed/Blocked ──────────────────────────────────────────────────────────

BLOCKED_IMPORTS = {
    "os", "sys", "subprocess", "shutil", "socket", "urllib",
    "requests", "httpx", "aiohttp", "ftplib", "smtplib",
    "pickle", "shelve", "marshal", "importlib", "__import__",
    "eval", "exec", "compile", "open", "builtins",
    "ctypes", "cffi", "threading", "multiprocessing",
}

ALLOWED_IMPORTS = {
    "pandas", "numpy", "scipy", "math", "statistics",
    "datetime", "dateutil", "pytz", "calendar",
    "pandas_ta", "talib", "ta",
    "collections", "itertools", "functools", "operator",
    "typing", "dataclasses", "enum", "abc",
    "json", "re", "string", "decimal", "fractions",
    "random",  # allowed but seeded
}

REQUIRED_FUNCTIONS = {
    "generate_signals",  # Must return a DataFrame with 'signal' column
}

OPTIONAL_FUNCTIONS = {
    "initialize",       # Called once at start
    "on_bar",           # Called on each bar (for Backtrader-style)
    "calculate_position_size",
    "on_trade_open",
    "on_trade_close",
}

SIGNAL_COLUMN = "signal"  # Required column in output


@dataclass
class ValidationResult:
    is_valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    info: List[str] = field(default_factory=list)
    detected_indicators: List[str] = field(default_factory=list)
    strategy_type: str = "signal_based"  # signal_based | event_based
    has_ml: bool = False
    estimated_complexity: str = "low"  # low | medium | high


class StrategyValidator:
    """
    Validates trading strategy code without executing it.
    Uses AST analysis for static checking.
    """

    def validate(self, code: str) -> ValidationResult:
        result = ValidationResult(is_valid=True)

        # 1. Basic syntax check
        self._check_syntax(code, result)
        if not result.is_valid:
            return result

        # 2. Parse AST
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            result.is_valid = False
            result.errors.append(f"Parse error: {e}")
            return result

        # 3. Security checks
        self._check_security(tree, result)

        # 4. Structure checks
        self._check_structure(tree, code, result)

        # 5. Detect indicators & complexity
        self._detect_features(tree, code, result)

        # 6. Final verdict
        if result.errors:
            result.is_valid = False

        return result

    def _check_syntax(self, code: str, result: ValidationResult):
        try:
            compile(code, "<strategy>", "exec")
        except SyntaxError as e:
            result.is_valid = False
            result.errors.append(
                f"Syntax error on line {e.lineno}: {e.msg}"
            )

    def _check_security(self, tree: ast.AST, result: ValidationResult):
        for node in ast.walk(tree):
            # Block dangerous imports
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                module = ""
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        module = alias.name.split(".")[0]
                        if module in BLOCKED_IMPORTS:
                            result.errors.append(
                                f"Blocked import: '{alias.name}' is not allowed in strategies"
                            )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    module = node.module.split(".")[0]
                    if module in BLOCKED_IMPORTS:
                        result.errors.append(
                            f"Blocked import: '{node.module}' is not allowed in strategies"
                        )
                    elif module not in ALLOWED_IMPORTS:
                        result.warnings.append(
                            f"Unknown import '{node.module}' — verify it's available"
                        )

            # Block __import__, eval, exec calls
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    if node.func.id in {"eval", "exec", "__import__", "compile"}:
                        result.errors.append(
                            f"Blocked function call: '{node.func.id}' is not allowed"
                        )

            # Block attribute access to os, sys via getattr tricks
            if isinstance(node, ast.Attribute):
                if node.attr in {"__class__", "__bases__", "__subclasses__",
                                  "__globals__", "__builtins__"}:
                    result.errors.append(
                        f"Blocked attribute access: '{node.attr}'"
                    )

    def _check_structure(self, tree: ast.AST, code: str, result: ValidationResult):
        """Check for required functions and valid structure."""
        defined_functions = {
            node.name for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
        }

        # Check for generate_signals OR on_bar (supports both API styles)
        has_signal = "generate_signals" in defined_functions
        has_onbar = "on_bar" in defined_functions

        if not has_signal and not has_onbar:
            result.errors.append(
                "Strategy must define either:\n"
                "  • generate_signals(df) → returns DataFrame with 'signal' column\n"
                "  • on_bar(context, data) → Backtrader-style event handler"
            )
        elif has_signal:
            result.strategy_type = "signal_based"
            result.info.append("✓ Signal-based strategy detected (generate_signals)")
        elif has_onbar:
            result.strategy_type = "event_based"
            result.info.append("✓ Event-based strategy detected (on_bar)")

        # Warn about missing optional helpers
        if "calculate_position_size" not in defined_functions:
            result.warnings.append(
                "No calculate_position_size() function — default fixed sizing will be used"
            )

    def _detect_features(self, tree: ast.AST, code: str, result: ValidationResult):
        """Detect indicators, ML usage, complexity."""
        code_lower = code.lower()

        # Detect indicators
        indicator_patterns = {
            "SMA": r"\bsma\b|\bsimple_moving_average\b",
            "EMA": r"\bema\b|\bexponential_moving_average\b",
            "RSI": r"\brsi\b",
            "MACD": r"\bmacd\b",
            "Bollinger Bands": r"\bbbands\b|\bbollinger\b",
            "ATR": r"\batr\b",
            "Stochastic": r"\bstoch\b",
            "VWAP": r"\bvwap\b",
            "Supertrend": r"\bsupertrend\b",
            "Ichimoku": r"\bichimoku\b",
            "CCI": r"\bcci\b",
            "OBV": r"\bobv\b",
        }
        for name, pattern in indicator_patterns.items():
            if re.search(pattern, code_lower):
                result.detected_indicators.append(name)

        if result.detected_indicators:
            result.info.append(
                f"✓ Indicators detected: {', '.join(result.detected_indicators)}"
            )

        # ML detection
        ml_libs = ["sklearn", "tensorflow", "torch", "xgboost", "lightgbm"]
        result.has_ml = any(lib in code_lower for lib in ml_libs)
        if result.has_ml:
            result.warnings.append(
                "ML libraries detected — ensure models are pre-trained and loaded efficiently"
            )

        # Complexity estimate
        lines = len(code.strip().splitlines())
        node_count = sum(1 for _ in ast.walk(ast.parse(code)))
        if lines > 200 or node_count > 500:
            result.estimated_complexity = "high"
        elif lines > 80 or node_count > 200:
            result.estimated_complexity = "medium"
        result.info.append(
            f"Strategy: {lines} lines, complexity: {result.estimated_complexity}"
        )


class StrategyExecutionSandbox:
    """
    Safe execution environment for strategy code.
    Provides controlled globals and prevents side effects.
    """

    SAFE_GLOBALS = {
        "__builtins__": {
            # Math
            "abs": abs, "round": round, "min": min, "max": max,
            "sum": sum, "len": len, "range": range, "enumerate": enumerate,
            "zip": zip, "map": map, "filter": filter, "sorted": sorted,
            "reversed": reversed, "list": list, "dict": dict, "set": set,
            "tuple": tuple, "int": int, "float": float, "str": str,
            "bool": bool, "type": type, "isinstance": isinstance,
            "hasattr": hasattr, "getattr": getattr, "setattr": setattr,
            "print": print,  # Allow print for debugging
            "ValueError": ValueError, "TypeError": TypeError,
            "IndexError": IndexError, "KeyError": KeyError,
            "Exception": Exception, "NotImplementedError": NotImplementedError,
            "True": True, "False": False, "None": None,
        }
    }

    def execute_strategy(
        self,
        code: str,
        df,
        parameters: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """
        Execute strategy code in sandbox and return signals.

        Args:
            code: Validated Python strategy code
            df: OHLCV DataFrame
            parameters: Optional strategy parameters

        Returns:
            Dict with 'signals' DataFrame and optional metadata
        """
        import pandas as pd
        import numpy as np

        # Build execution namespace
        namespace = dict(self.SAFE_GLOBALS)
        namespace["__builtins__"] = dict(namespace["__builtins__"])

        # Inject safe libraries
        namespace["pd"] = pd
        namespace["pandas"] = pd
        namespace["np"] = np
        namespace["numpy"] = np

        try:
            import pandas_ta as ta
            namespace["ta"] = ta
            namespace["pandas_ta"] = ta
        except ImportError:
            pass

        try:
            import talib
            namespace["talib"] = talib
        except ImportError:
            pass

        namespace["parameters"] = parameters or {}
        namespace["params"] = parameters or {}

        # Execute the strategy code
        try:
            exec(textwrap.dedent(code), namespace)
        except Exception as e:
            raise StrategyExecutionError(
                f"Strategy code error: {type(e).__name__}: {e}\n"
                f"{traceback.format_exc()}"
            )

        # Call generate_signals
        if "generate_signals" in namespace:
            try:
                signals_df = namespace["generate_signals"](df.copy())
            except Exception as e:
                raise StrategyExecutionError(
                    f"generate_signals() error: {type(e).__name__}: {e}\n"
                    f"{traceback.format_exc()}"
                )

            # Validate output
            if not isinstance(signals_df, pd.DataFrame):
                raise StrategyExecutionError(
                    f"generate_signals() must return a pandas DataFrame, got {type(signals_df)}"
                )
            if SIGNAL_COLUMN not in signals_df.columns:
                raise StrategyExecutionError(
                    f"Output DataFrame must have a '{SIGNAL_COLUMN}' column.\n"
                    f"Expected values: 1 (long), -1 (short), 0 (flat).\n"
                    f"Got columns: {list(signals_df.columns)}"
                )

            # Extract position sizing if available
            position_sizes = None
            if "position_size" in signals_df.columns:
                position_sizes = signals_df["position_size"]

            return {
                "signals": signals_df[SIGNAL_COLUMN].fillna(0),
                "signals_df": signals_df,
                "position_sizes": position_sizes,
                "extra_data": {
                    col: signals_df[col]
                    for col in signals_df.columns
                    if col not in [SIGNAL_COLUMN, "position_size"]
                },
            }

        raise StrategyExecutionError(
            "No executable strategy function found. "
            "Define generate_signals(df) or on_bar(context, data)."
        )


class StrategyExecutionError(Exception):
    pass
