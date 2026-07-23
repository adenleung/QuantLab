from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .data import Bar, synthetic_bars


@dataclass(frozen=True, slots=True)
class ResearchResult:
    # ``rankings`` and ``factor_scores`` remain for Phase 2/early Phase 3 callers.
    rankings: dict[str, list[str]]
    factor_scores: dict[str, list[float]]
    regimes: list[dict[str, Any]]
    anomalies: list[dict[str, Any]]
    feature_table: list[dict[str, Any]] = field(default_factory=list)
    analytics: dict[str, dict[str, float]] = field(default_factory=dict)


def _array(values: Sequence[float], name: str = "values") -> np.ndarray:
    result = np.asarray(values, dtype=float)
    if result.ndim != 1 or not np.all(np.isfinite(result)):
        raise ValueError(f"{name} must be a finite one-dimensional sequence")
    return result


def align_series(bars_by_symbol: dict[str, list[Bar]]) -> dict[str, list[Bar]]:
    """Inner-align bars by calendar date, sorted chronologically."""
    if not bars_by_symbol:
        return {}
    if any(not bars for bars in bars_by_symbol.values()):
        return {symbol: [] for symbol in bars_by_symbol}
    indexed = {
        symbol: {bar.timestamp.date(): bar for bar in sorted(bars, key=lambda item: item.timestamp)}
        for symbol, bars in bars_by_symbol.items()
    }
    common = sorted(set.intersection(*(set(items) for items in indexed.values())))
    return {symbol: [items[date] for date in common] for symbol, items in indexed.items()}


def calculate_returns(closes: Sequence[float], method: str = "log") -> list[float]:
    prices = _array(closes, "closes")
    if np.any(prices <= 0):
        raise ValueError("closes must be positive")
    if len(prices) < 2:
        return []
    if method == "simple":
        return (prices[1:] / prices[:-1] - 1.0).tolist()
    if method == "log":
        return np.log(prices[1:] / prices[:-1]).tolist()
    raise ValueError("method must be 'simple' or 'log'")


def compute_returns(bars_by_symbol: dict[str, list[Bar]], method: str = "log") -> dict[str, list[float]]:
    aligned = align_series(bars_by_symbol)
    return {symbol: calculate_returns([bar.close for bar in bars], method) for symbol, bars in aligned.items()}


def rolling_stats(bars: list[Bar], window: int = 20, method: str = "log") -> dict[str, list[float]]:
    if window <= 0:
        raise ValueError("window must be positive")
    returns = np.asarray(calculate_returns([bar.close for bar in bars], method))
    if len(returns) < window:
        return {"return": [], "volatility": []}
    chunks = [returns[index - window + 1:index + 1] for index in range(window - 1, len(returns))]
    return {
        "return": [float(np.prod(1 + chunk) - 1) if method == "simple" else float(np.sum(chunk)) for chunk in chunks],
        "volatility": [float(np.std(chunk, ddof=1)) if len(chunk) > 1 else 0.0 for chunk in chunks],
    }


def rolling_correlation(left: Sequence[float], right: Sequence[float], window: int = 20) -> list[float]:
    a, b = _array(left, "left"), _array(right, "right")
    if len(a) != len(b) or window < 2:
        raise ValueError("series must have equal length and window must be at least 2")
    output = []
    for end in range(window, len(a) + 1):
        x, y = a[end - window:end], b[end - window:end]
        output.append(0.0 if np.std(x) == 0 or np.std(y) == 0 else float(np.corrcoef(x, y)[0, 1]))
    return output


def rolling_beta(asset_returns: Sequence[float], benchmark_returns: Sequence[float], window: int = 20) -> list[float]:
    asset, benchmark = _array(asset_returns, "asset_returns"), _array(benchmark_returns, "benchmark_returns")
    if len(asset) != len(benchmark) or window < 2:
        raise ValueError("series must have equal length and window must be at least 2")
    output = []
    for end in range(window, len(asset) + 1):
        x, market = asset[end - window:end], benchmark[end - window:end]
        variance = float(np.var(market, ddof=1))
        output.append(0.0 if variance == 0 else float(np.cov(x, market, ddof=1)[0, 1] / variance))
    return output


def compute_correlation(bars_by_symbol: dict[str, list[Bar]], lookback: int = 20) -> dict[tuple[str, str], float]:
    if lookback < 2:
        raise ValueError("lookback must be at least 2")
    returns = compute_returns(bars_by_symbol)
    result: dict[tuple[str, str], float] = {}
    symbols = sorted(returns)
    for index, left in enumerate(symbols):
        for right in symbols[index + 1:]:
            window = min(lookback, len(returns[left]), len(returns[right]))
            if window >= 2:
                result[(left, right)] = rolling_correlation(returns[left][-window:], returns[right][-window:], window)[0]
    return result


def compute_pca(
    return_matrix: Sequence[Sequence[float]], n_components: int = 1, *, train_size: int | None = None,
    symbols: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Fit PCA with NumPy SVD on training rows only, then transform every row."""
    matrix = np.asarray(return_matrix, dtype=float)
    if matrix.size == 0:
        return {"components": [], "scores": [], "explained_variance_ratio": [], "symbol_loadings": {}}
    if matrix.ndim != 2 or not np.all(np.isfinite(matrix)):
        raise ValueError("return_matrix must be a finite rectangular matrix")
    rows, columns = matrix.shape
    fit_rows = rows if train_size is None else train_size
    if not 2 <= fit_rows <= rows:
        raise ValueError("train_size must be between 2 and the number of rows")
    maximum = min(fit_rows, columns)
    if not 1 <= n_components <= maximum:
        raise ValueError("n_components exceeds the available PCA dimensions")
    if symbols is not None and len(symbols) != columns:
        raise ValueError("symbols must match matrix columns")
    training = matrix[:fit_rows]
    means = training.mean(axis=0)
    scales = training.std(axis=0, ddof=0)
    scales[scales == 0] = 1.0
    standardized_training = (training - means) / scales
    _, singular_values, vt = np.linalg.svd(standardized_training, full_matrices=False)
    components = vt[:n_components]
    # Resolve SVD's arbitrary sign for deterministic reports.
    for component in components:
        pivot = int(np.argmax(np.abs(component)))
        if component[pivot] < 0:
            component *= -1
    eigenvalues = singular_values ** 2 / max(fit_rows - 1, 1)
    total = float(eigenvalues.sum())
    ratios = eigenvalues[:n_components] / total if total else np.zeros(n_components)
    scores = ((matrix - means) / scales) @ components.T
    component_output: Any = components[0].tolist() if n_components == 1 else components.tolist()
    names = list(symbols) if symbols is not None else [f"feature_{index}" for index in range(columns)]
    loadings = {name: components[:, index].tolist() for index, name in enumerate(names)}
    return {
        "components": component_output,
        "scores": scores[:, 0].tolist() if n_components == 1 else scores.tolist(),
        "explained_variance_ratio": ratios.tolist(),
        "symbol_loadings": loadings,
        "training_mean": means.tolist(),
        "training_scale": scales.tolist(),
        "train_size": fit_rows,
    }


def pca_from_bars(bars_by_symbol: dict[str, list[Bar]], n_components: int = 1,
                  *, train_size: int | None = None, method: str = "log") -> dict[str, Any]:
    """Date-align symbol prices, form return rows, and run leakage-safe PCA."""
    aligned = align_series(bars_by_symbol)
    symbols = sorted(aligned)
    if not symbols:
        return compute_pca([], n_components, train_size=train_size, symbols=symbols)
    returns = compute_returns({symbol: aligned[symbol] for symbol in symbols}, method)
    matrix = np.column_stack([returns[symbol] for symbol in symbols])
    result = compute_pca(matrix, n_components, train_size=train_size, symbols=symbols)
    result["dates"] = [bar.timestamp.date().isoformat() for bar in aligned[symbols[0]][1:]]
    return result


def risk_metrics(
    returns: Sequence[float], *, benchmark_returns: Sequence[float] | None = None,
    periods_per_year: int = 252, risk_free_rate: float = 0.0, confidence: float = 0.95,
) -> dict[str, float]:
    values = _array(returns, "returns")
    if len(values) == 0 or periods_per_year <= 0 or not 0 < confidence < 1 or np.any(values <= -1):
        raise ValueError("returns and metric parameters are invalid")
    mean, volatility = float(values.mean()), float(values.std(ddof=1)) if len(values) > 1 else 0.0
    annual_return = float(np.prod(1 + values) ** (periods_per_year / len(values)) - 1)
    annual_volatility = volatility * math.sqrt(periods_per_year)
    excess = mean - risk_free_rate / periods_per_year
    downside = float(np.sqrt(np.mean(np.minimum(values - risk_free_rate / periods_per_year, 0) ** 2)))
    equity = np.concatenate(([1.0], np.cumprod(1 + values)))
    drawdowns = equity / np.maximum.accumulate(equity) - 1
    max_drawdown = float(drawdowns.min())
    var = float(-np.quantile(values, 1 - confidence))
    tail = values[values <= np.quantile(values, 1 - confidence)]
    output = {
        "annualized_return": annual_return,
        "annualized_volatility": annual_volatility,
        "sharpe": 0.0 if volatility == 0 else excess / volatility * math.sqrt(periods_per_year),
        "sortino": 0.0 if downside == 0 else excess / downside * math.sqrt(periods_per_year),
        "maximum_drawdown": max_drawdown,
        "calmar": 0.0 if max_drawdown == 0 else annual_return / abs(max_drawdown),
        "var": var,
        "cvar": float(-tail.mean()) if len(tail) else var,
    }
    if benchmark_returns is not None:
        benchmark = _array(benchmark_returns, "benchmark_returns")
        if len(benchmark) != len(values):
            raise ValueError("benchmark_returns must have the same length")
        variance = float(np.var(benchmark, ddof=1)) if len(benchmark) > 1 else 0.0
        beta = 0.0 if variance == 0 else float(np.cov(values, benchmark, ddof=1)[0, 1] / variance)
        output.update(beta=beta, alpha=(mean - beta * float(benchmark.mean())) * periods_per_year)
    return output


def turnover_and_cost(weights: Sequence[Sequence[float]], transaction_cost_bps: float = 0.0) -> dict[str, float]:
    matrix = np.asarray(weights, dtype=float)
    if matrix.ndim != 2 or matrix.shape[0] < 1 or not np.all(np.isfinite(matrix)) or transaction_cost_bps < 0:
        raise ValueError("weights must be a finite 2D sequence and costs non-negative")
    turnover = float(np.abs(np.diff(matrix, axis=0)).sum() / 2) if len(matrix) > 1 else 0.0
    return {"turnover": turnover, "transaction_cost_impact": turnover * transaction_cost_bps / 10_000}


def _rank(values: dict[str, float], descending: bool = True) -> dict[str, int]:
    ordered = sorted(values, key=lambda symbol: ((-values[symbol]) if descending else values[symbol], symbol))
    return {symbol: rank for rank, symbol in enumerate(ordered, 1)}


def cross_sectional_features(data: dict[str, list[Bar]], lookback: int = 20) -> list[dict[str, Any]]:
    if lookback < 2:
        raise ValueError("lookback must be at least 2")
    aligned = align_series(data)
    if not aligned or any(len(bars) <= lookback for bars in aligned.values()):
        return []
    symbols = sorted(aligned)
    simple = {symbol: np.asarray(calculate_returns([bar.close for bar in aligned[symbol]], "simple")) for symbol in symbols}
    rows: list[dict[str, Any]] = []
    for return_index in range(lookback - 1, len(simple[symbols[0]])):
        windows = {symbol: simple[symbol][return_index - lookback + 1:return_index + 1] for symbol in symbols}
        momentum = {symbol: float(np.prod(1 + window) - 1) for symbol, window in windows.items()}
        averages = {symbol: float(window.mean()) for symbol, window in windows.items()}
        volatility = {symbol: float(window.std(ddof=1)) for symbol, window in windows.items()}
        ranks = (_rank(momentum), _rank(averages), _rank(volatility, descending=False))
        date = aligned[symbols[0]][return_index + 1].timestamp.date().isoformat()
        for symbol in symbols:
            rows.append({"date": date, "symbol": symbol, "momentum": momentum[symbol],
                         "average_return": averages[symbol], "volatility": volatility[symbol],
                         "momentum_rank": ranks[0][symbol], "average_return_rank": ranks[1][symbol],
                         "volatility_rank": ranks[2][symbol]})
    return rows


def detect_regimes(bars: list[Bar], fast_window: int = 20, slow_window: int = 60,
                   trend_threshold: float = 0.0, vol_threshold: float = 0.02) -> list[dict[str, Any]]:
    if fast_window <= 0 or slow_window <= 1 or vol_threshold < 0:
        raise ValueError("invalid regime parameters")
    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    returns = np.asarray(calculate_returns([bar.close for bar in ordered]))
    regimes = []
    start = max(fast_window, slow_window) - 1
    # Each classification uses returns ending on its own date only.
    for index in range(start, len(returns)):
        trend = float(returns[index - fast_window + 1:index + 1].mean())
        volatility = float(returns[index - slow_window + 1:index + 1].std(ddof=1))
        direction = "bull" if trend >= trend_threshold else "bear"
        level = "low_volatility" if volatility < vol_threshold else "high_volatility"
        regimes.append({"date": ordered[index + 1].timestamp.date().isoformat(), "regime": f"{direction}/{level}",
                        "trend": trend, "volatility": volatility})
    # Small samples still produce a point using only observations available at the end.
    if not regimes and len(returns):
        trend_window, vol_window = returns[-min(fast_window, len(returns)):], returns[-min(slow_window, len(returns)):]
        trend, volatility = float(trend_window.mean()), float(vol_window.std(ddof=1)) if len(vol_window) > 1 else 0.0
        regimes.append({"date": ordered[-1].timestamp.date().isoformat(), "regime": f"{'bull' if trend >= trend_threshold else 'bear'}/{'low_volatility' if volatility < vol_threshold else 'high_volatility'}", "trend": trend, "volatility": volatility})
    return regimes


def detect_anomalies(bars: list[Bar], window: int = 20, threshold: float = 2.0,
                     method: str = "zscore", kinds: Sequence[str] = ("return", "volume", "volatility")) -> list[dict[str, Any]]:
    if window < 2 or threshold <= 0 or method not in {"zscore", "mad"}:
        raise ValueError("invalid anomaly parameters")
    if any(kind not in {"return", "volume", "volatility"} for kind in kinds):
        raise ValueError("unsupported anomaly kind")
    ordered = sorted(bars, key=lambda bar: bar.timestamp)
    returns = np.asarray(calculate_returns([bar.close for bar in ordered]))
    volume = np.asarray([bar.volume for bar in ordered[1:]], dtype=float)
    volatility = np.abs(returns)
    series = {"return": returns, "volume": volume, "volatility": volatility}
    anomalies = []
    for kind in kinds:
        values = series[kind]
        for index in range(window, len(values)):
            history = values[index - window:index]  # explicitly excludes current observation
            if method == "zscore":
                center, scale = float(history.mean()), float(history.std(ddof=0))
                score = 0.0 if scale == 0 else float((values[index] - center) / scale)
            else:
                center = float(np.median(history))
                mad = float(np.median(np.abs(history - center)))
                score = 0.0 if mad == 0 else float(0.67448975 * (values[index] - center) / mad)
            if abs(score) > threshold:
                anomalies.append({"date": ordered[index + 1].timestamp.date().isoformat(), "type": kind,
                                  "method": method, "score": score, "z_score": score, "value": float(values[index])})
    return anomalies


def monte_carlo_simulation(returns: Sequence[float], horizon: int = 12, simulations: int = 1000,
                           seed: int | None = None) -> list[list[float]]:
    values = _array(returns, "returns")
    if horizon <= 0 or simulations <= 0 or np.any(values <= -1):
        raise ValueError("invalid Monte Carlo inputs")
    rng = np.random.default_rng(seed)
    if len(values) == 0:
        return np.ones((simulations, horizon + 1)).tolist()
    sampled = rng.choice(values, size=(simulations, horizon), replace=True)
    paths = np.concatenate((np.ones((simulations, 1)), np.cumprod(1 + sampled, axis=1)), axis=1)
    return paths.tolist()


def monte_carlo_report(returns_by_symbol: dict[str, Sequence[float]], weights: Sequence[float] | None = None,
                       horizon: int = 252, simulations: int = 1000, seed: int | None = None,
                       percentiles: Sequence[float] = (5, 25, 50, 75, 95)) -> dict[str, Any]:
    if not returns_by_symbol:
        raise ValueError("returns_by_symbol cannot be empty")
    matrix = np.column_stack([_array(values, symbol) for symbol, values in returns_by_symbol.items()])
    if len({len(values) for values in returns_by_symbol.values()}) != 1 or len(matrix) == 0:
        raise ValueError("return histories must be non-empty and equally sized")
    weight_array = np.full(matrix.shape[1], 1 / matrix.shape[1]) if weights is None else _array(weights, "weights")
    if len(weight_array) != matrix.shape[1] or np.any(weight_array < 0) or not np.isclose(weight_array.sum(), 1.0):
        raise ValueError("weights must be non-negative, match symbols, and sum to one")
    if any(not 0 <= value <= 100 for value in percentiles):
        raise ValueError("percentiles must be between 0 and 100")
    portfolio_returns = matrix @ weight_array
    paths = np.asarray(monte_carlo_simulation(portfolio_returns, horizon, simulations, seed))
    ending = paths[:, -1]
    drawdowns = paths / np.maximum.accumulate(paths, axis=1) - 1
    maximum_drawdowns = drawdowns.min(axis=1)
    return {"expected_ending_equity": float(ending.mean()),
            "percentile_outcomes": {str(value): float(np.percentile(ending, value)) for value in percentiles},
            "probability_of_loss": float(np.mean(ending < 1.0)),
            "maximum_drawdowns": maximum_drawdowns.tolist(),
            "maximum_drawdown_percentiles": {str(value): float(np.percentile(maximum_drawdowns, value)) for value in percentiles},
            "paths": paths.tolist(), "weights": weight_array.tolist(), "seed": seed}


def run_cross_sectional_research(data: dict[str, list[Bar]], benchmark: list[Bar], lookback: int = 20) -> ResearchResult:
    shortest = min((len(bars) for bars in data.values()), default=0)
    effective_lookback = min(lookback, max(2, shortest - 1))
    table = cross_sectional_features(data, effective_lookback)
    if not table:
        return ResearchResult({}, {}, detect_regimes(benchmark), [], [])
    latest_date = table[-1]["date"]
    latest = [row for row in table if row["date"] == latest_date]
    ordered = [row["symbol"] for row in sorted(latest, key=lambda row: (row["momentum_rank"], row["symbol"]))]
    # Compatibility mapping; the canonical ranking is the date-by-symbol feature table.
    rankings = {symbol: [symbol] + [other for other in ordered if other != symbol] for symbol in ordered}
    scores = {row["symbol"]: [row["momentum"], row["average_return"], row["volatility"]] for row in latest}
    analytics = {symbol: risk_metrics(calculate_returns([bar.close for bar in bars], "simple")) for symbol, bars in align_series(data).items()}
    anomalies = [dict(item, symbol=symbol) for symbol, bars in data.items() for item in detect_anomalies(bars, window=min(lookback, max(2, len(bars) - 2)))]
    return ResearchResult(rankings, scores, detect_regimes(benchmark), anomalies, table, analytics)


def export_research_results(path: str | Path, results: ResearchResult) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    fields = ["date", "symbol", "momentum", "average_return", "volatility", "momentum_rank", "average_return_rank", "volatility_rank"]
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows({field: row[field] for field in fields} for row in results.feature_table)


def research_cli(symbols: list[str] | None = None, output_csv: str | None = None) -> ResearchResult:
    symbols = symbols or ["AAPL", "MSFT", "GOOG"]
    if len(set(symbols)) != len(symbols) or not symbols:
        raise ValueError("symbols must be non-empty and unique")
    data = {symbol: synthetic_bars(80, seed=7 + index) for index, symbol in enumerate(symbols)}
    result = run_cross_sectional_research(data, synthetic_bars(80, seed=11), lookback=10)
    if output_csv:
        export_research_results(output_csv, result)
    return result


def describe_research_methods() -> str:
    return "QuantLab uses historical, point-in-time statistics for education and offline simulation only; results do not predict future returns."
