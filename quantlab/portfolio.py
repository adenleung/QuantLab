"""Leakage-safe walk-forward portfolio simulation and CSV exports."""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from .allocation import allocate, regularize_covariance, risk_contributions, validate_weights, volatility_target
from .data import Bar, synthetic_bars
from .research import align_series, risk_metrics

METHODS = ("equal_weight", "market_cap", "inverse_volatility", "minimum_variance", "risk_parity", "signal_weighted", "cash")


@dataclass(frozen=True, slots=True)
class PortfolioConfig:
    train_size: int = 100
    validation_size: int = 30
    test_size: int = 30
    step_size: int = 30
    minimum_history: int = 40
    estimation_window: int = 100
    expanding: bool = True
    rebalance: str = "weekly"
    custom_rebalance_days: int = 5
    holding_period: int = 1
    transaction_cost_bps: float = 10.0
    slippage_bps: float = 2.0
    minimum_cost: float = 0.0
    max_weight: float = .5
    min_cash: float = .05
    max_cash: float = 1.0
    max_sector: float = .7
    max_cluster: float = .8
    volatility_target: float = .15
    minimum_risky: float = 0.0
    maximum_risky: float = .95
    turnover_limit: float = .5
    minimum_trade: float = .01
    no_trade_buffer: float = .01
    drawdown_warning: float = -.15
    loss_limit: float = -.25
    stale_days: int = 5
    shrinkage: float = .1

    def __post_init__(self) -> None:
        if min(self.train_size, self.validation_size, self.test_size, self.step_size, self.minimum_history, self.estimation_window, self.holding_period) <= 0:
            raise ValueError("window parameters must be positive")
        if self.step_size < self.test_size or self.rebalance not in {"daily", "weekly", "monthly", "custom"}:
            raise ValueError("invalid step or rebalance schedule")
        if min(self.transaction_cost_bps, self.slippage_bps, self.minimum_cost) < 0 or not 0 < self.max_weight <= 1:
            raise ValueError("invalid costs or maximum weight")
        if not 0 <= self.min_cash <= self.max_cash <= 1 or not 0 <= self.turnover_limit <= 1:
            raise ValueError("invalid cash or turnover limits")


@dataclass(frozen=True, slots=True)
class PortfolioResult:
    daily: list[dict[str, Any]]
    allocations: list[dict[str, Any]]
    folds: list[dict[str, Any]]
    comparisons: list[dict[str, Any]]
    stress: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: dict[str, Any] = field(default_factory=dict)


def aligned_return_data(data: Mapping[str, list[Bar]], benchmark: list[Bar]) -> tuple[list[str], list[str], np.ndarray, np.ndarray, dict[str, list[Bar]]]:
    aligned = align_series(dict(data, __benchmark__=benchmark))
    symbols = sorted(symbol for symbol in aligned if symbol != "__benchmark__")
    if not symbols or any(len(aligned[symbol]) < 3 for symbol in aligned): raise ValueError("insufficient aligned history")
    closes = np.column_stack([[bar.close for bar in aligned[symbol]] for symbol in symbols])
    benchmark_closes = np.asarray([bar.close for bar in aligned["__benchmark__"]])
    if not np.all(np.isfinite(closes)) or np.any(closes <= 0): raise ValueError("prices must be finite and positive")
    returns = closes[1:] / closes[:-1] - 1; benchmark_returns = benchmark_closes[1:] / benchmark_closes[:-1] - 1
    dates = [bar.timestamp.date().isoformat() for bar in aligned[symbols[0]][1:]]
    return dates, symbols, returns, benchmark_returns, aligned


def _scheduled(index: int, dates: list[str], config: PortfolioConfig) -> tuple[bool, str]:
    if index == 0: return True, "start_of_holding_period"
    if index % config.holding_period != 0: return False, "minimum_holding_period"
    if config.rebalance == "daily": return True, "daily_schedule"
    if config.rebalance == "weekly": return index % 5 == 0, "weekly_schedule"
    if config.rebalance == "custom": return index % config.custom_rebalance_days == 0, "custom_schedule"
    return dates[index][:7] != dates[index - 1][:7], "monthly_schedule"


def _signals(history: np.ndarray, symbols: Sequence[str]) -> dict[str, float]:
    lookback = min(20, len(history)); momentum = np.prod(1 + history[-lookback:], axis=0) - 1
    return {symbol: max(float(value), 0) for symbol, value in zip(symbols, momentum)}


def _point_in_time_caps(market_caps: Mapping[str, Any] | None, date: str) -> Mapping[str, float] | None:
    if market_caps is None: return None
    if market_caps and all(isinstance(value, Mapping) for value in market_caps.values()):
        eligible = [key for key in market_caps if key <= date]
        if not eligible: return None
        return market_caps[max(eligible)]
    return market_caps


def _apply_turnover_controls(current: Mapping[str, float], target: Mapping[str, float], config: PortfolioConfig) -> dict[str, float]:
    symbols = list(target)
    adjusted = {symbol: (current.get(symbol, 0.0) if abs(target[symbol] - current.get(symbol, 0.0)) < max(config.minimum_trade, config.no_trade_buffer) else target[symbol]) for symbol in symbols}
    total = sum(adjusted.values()); adjusted = {symbol: value / total for symbol, value in adjusted.items()}
    turnover = sum(abs(adjusted[symbol] - current.get(symbol, 0.0)) for symbol in symbols) / 2
    if turnover > config.turnover_limit and turnover > 0:
        scale = config.turnover_limit / turnover
        adjusted = {symbol: current.get(symbol, 0.0) + scale * (adjusted[symbol] - current.get(symbol, 0.0)) for symbol in symbols}
    total = sum(adjusted.values()); adjusted = {symbol: value / total for symbol, value in adjusted.items()}
    validate_weights(adjusted); return adjusted


def _method_weights(method: str, history: np.ndarray, symbols: list[str], config: PortfolioConfig,
                    market_caps: Mapping[str, float] | None, sectors: Mapping[str, str] | None,
                    clusters: Mapping[str, str] | None) -> tuple[dict[str, float], dict[str, float]]:
    constraints = dict(max_weight=config.max_weight, min_cash=config.min_cash, max_cash=config.max_cash,
                       sectors=sectors, max_sector=config.max_sector, clusters=clusters, max_cluster=config.max_cluster)
    try:
        weights = allocate(method, history, symbols, market_caps=market_caps, signals=_signals(history, symbols),
                           shrinkage=config.shrinkage, **constraints)
    except (ValueError, np.linalg.LinAlgError):
        weights = allocate("equal_weight", history, symbols, **constraints)
    if method == "cash": return weights, {"target_volatility": config.volatility_target, "estimated_volatility": 0.0, "scale": 0.0}
    covariance = regularize_covariance(history, config.shrinkage)
    return volatility_target(weights, covariance, target=config.volatility_target,
                             minimum_risky=config.minimum_risky, maximum_risky=config.maximum_risky)


def simulate_method(method: str, dates: list[str], symbols: list[str], returns: np.ndarray,
                    benchmark_returns: np.ndarray, start: int, end: int, history_start: int,
                    config: PortfolioConfig, fold: int, market_caps: Mapping[str, float] | None = None,
                    sectors: Mapping[str, str] | None = None, clusters: Mapping[str, str] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    weights = {symbol: 0.0 for symbol in symbols}; weights["CASH"] = 1.0
    equity = peak = 1.0; daily, audits = [], []
    for local_index, index in enumerate(range(start, end)):
        rebalance, reason = _scheduled(local_index, dates[start:end], config)
        cost = turnover = 0.0; estimated_volatility = 0.0
        pretrade = dict(weights)
        if equity / peak - 1 <= config.loss_limit:
            target = {symbol: 0.0 for symbol in symbols}; target["CASH"] = 1.0; rebalance = True; reason = "portfolio_loss_limit"
        elif rebalance:
            estimation_start = history_start if config.expanding else max(history_start, index - config.estimation_window)
            history = returns[estimation_start:index]
            if len(history) < config.minimum_history: target = dict(weights); reason = "insufficient_history"
            else:
                target, vol_report = _method_weights(method, history, symbols, config,
                                                     _point_in_time_caps(market_caps, dates[index]), sectors, clusters)
                estimated_volatility = vol_report["estimated_volatility"]
                stale = [position for position in range(len(symbols)) if len(history) >= config.stale_days and np.all(history[-config.stale_days:, position] == 0)]
                if stale:
                    released = sum(target[symbols[position]] for position in stale)
                    for position in stale: target[symbols[position]] = 0.0
                    target["CASH"] += released; reason += "+stale_price_protection"
                if equity / peak - 1 <= config.drawdown_warning:
                    for symbol in symbols: target[symbol] *= .5
                    target["CASH"] = 1 - sum(target[symbol] for symbol in symbols); reason += "+drawdown_reduction"
            target = _apply_turnover_controls(weights, target, config)
        else: target = dict(weights)
        if rebalance:
            turnover = sum(abs(target[symbol] - weights.get(symbol, 0)) for symbol in target) / 2
            cost = max(turnover * (config.transaction_cost_bps + config.slippage_bps) / 10_000,
                       config.minimum_cost if turnover > 0 else 0.0)
            if cost > target["CASH"]: cost = target["CASH"]
            contributions = risk_contributions(target, regularize_covariance(returns[max(history_start, index-config.estimation_window):index], config.shrinkage)) if index - max(history_start, index-config.estimation_window) >= 2 else None
            for asset_index, symbol in enumerate(symbols + ["CASH"]):
                risk_value = 0.0 if symbol == "CASH" or contributions is None else contributions["percentage"][asset_index]
                audits.append({"date": dates[index], "fold": fold, "allocation_method": method, "symbol": symbol,
                               "pre_trade_weight": pretrade.get(symbol, 0), "target_weight": target[symbol],
                               "constrained_weight": target[symbol], "post_trade_weight": target[symbol],
                               "simulated_trade": target[symbol] - pretrade.get(symbol, 0),
                               "cost": cost * abs(target[symbol] - pretrade.get(symbol, 0)) / (2 * turnover) if turnover else 0,
                               "risk_contribution": risk_value, "rebalance_reason": reason})
            weights = target
        asset_weights = np.asarray([weights[symbol] for symbol in symbols])
        asset_contributions = {symbol: float(asset_weights[position] * returns[index, position]) for position, symbol in enumerate(symbols)}
        gross_return = float(sum(asset_contributions.values())); net_return = (1 - cost) * (1 + gross_return) - 1
        previous_equity = equity; equity *= 1 + net_return; peak = max(peak, equity); drawdown = equity / peak - 1
        denominator = 1 + gross_return
        if denominator <= 0: raise ValueError("portfolio value became non-positive")
        cash_before_drift = weights["CASH"]
        weights = {symbol: float(weights[symbol] * (1 + returns[index, position]) / denominator) for position, symbol in enumerate(symbols)}
        weights["CASH"] = float(cash_before_drift / denominator); total = sum(weights.values()); weights = {key: value / total for key, value in weights.items()}
        validate_weights(weights)
        if equity <= 0 or weights["CASH"] < -1e-10: raise AssertionError("portfolio accounting invariant failed")
        regime = "bull" if benchmark_returns[max(0, index-19):index+1].mean() >= 0 else "bear"
        daily.append({"date": dates[index], "fold": fold, "allocation_method": method, "gross_return": gross_return,
                      "net_return": net_return, "benchmark_return": float(benchmark_returns[index]), "transaction_cost": cost,
                      "turnover": turnover, "cash_weight": weights["CASH"], "portfolio_equity": equity,
                      "drawdown": drawdown, "estimated_volatility": estimated_volatility, "regime": regime,
                      "equity_reconciliation_error": equity - previous_equity * (1 + net_return),
                      "asset_contributions": asset_contributions})
    return daily, audits


def performance_summary(daily: Sequence[dict[str, Any]]) -> dict[str, float]:
    net = [row["net_return"] for row in daily]; benchmark = [row["benchmark_return"] for row in daily]
    metrics = risk_metrics(net, benchmark_returns=benchmark)
    active = np.asarray(net) - np.asarray(benchmark); tracking = float(active.std(ddof=1) * math.sqrt(252)) if len(active) > 1 else 0
    up = np.asarray(benchmark) > 0; down = np.asarray(benchmark) < 0
    rolling = [float(np.prod(1 + np.asarray(net[index:index+20])) - 1) for index in range(max(1, len(net)-19))]
    metrics.update(cumulative_return=float(np.prod(1 + np.asarray(net)) - 1),
                   gross_return=float(np.prod(1 + np.asarray([row["gross_return"] for row in daily])) - 1),
                   benchmark_return=float(np.prod(1 + np.asarray(benchmark)) - 1), tracking_error=tracking,
                   information_ratio=0.0 if tracking == 0 else float(active.mean() * 252 / tracking),
                   upside_capture=0.0 if not up.any() or np.asarray(benchmark)[up].mean() == 0 else float(np.asarray(net)[up].mean()/np.asarray(benchmark)[up].mean()),
                   downside_capture=0.0 if not down.any() or np.asarray(benchmark)[down].mean() == 0 else float(np.asarray(net)[down].mean()/np.asarray(benchmark)[down].mean()),
                   turnover=float(sum(row["turnover"] for row in daily)), transaction_cost_impact=float(sum(row["transaction_cost"] for row in daily)),
                   time_in_cash=float(np.mean([row["cash_weight"] for row in daily])),
                   percentage_time_held_in_cash=float(np.mean([row["cash_weight"] > 1e-12 for row in daily])),
                   worst_day=float(min(net)), worst_rolling_period=min(rolling))
    return metrics


def run_portfolio_research(data: Mapping[str, list[Bar]], benchmark: list[Bar], config: PortfolioConfig = PortfolioConfig(), *,
                           methods: Sequence[str] = METHODS, market_caps: Mapping[str, float] | None = None,
                           sectors: Mapping[str, str] | None = None, clusters: Mapping[str, str] | None = None) -> PortfolioResult:
    dates, symbols, returns, benchmark_returns, _ = aligned_return_data(data, benchmark)
    if any(method not in METHODS for method in methods): raise ValueError("unsupported method requested")
    first_test = config.train_size + config.validation_size; folds, daily, audits, comparisons = [], [], [], []
    fold_number = 1
    while first_test + config.test_size <= len(dates):
        train_start = 0 if config.expanding else max(0, first_test - config.validation_size - config.train_size)
        validation_start = first_test - config.validation_size
        attempts = []
        for method in methods:
            validation_daily, _ = simulate_method(method, dates, symbols, returns, benchmark_returns, validation_start, first_test,
                                                   train_start, config, fold_number, market_caps, sectors, clusters)
            attempts.append((performance_summary(validation_daily)["sharpe"], method))
        selected = max(attempts, key=lambda item: (item[0], item[1]))[1]
        validation_scores = {method: score for score, method in attempts}
        for method in methods:
            method_daily, method_audits = simulate_method(method, dates, symbols, returns, benchmark_returns, first_test,
                                                          first_test + config.test_size, train_start, config, fold_number,
                                                          market_caps, sectors, clusters)
            summary = performance_summary(method_daily)
            comparisons.append({"fold": fold_number, "allocation_method": method, "selected": method == selected,
                                "validation_score": validation_scores[method], **summary})
            if method == selected: daily.extend(method_daily); audits.extend(method_audits)
        selected_summary = next(row for row in comparisons if row["fold"] == fold_number and row["allocation_method"] == selected)
        folds.append({"fold": fold_number, "train_dates": f"{dates[train_start]}..{dates[validation_start-1]}",
                      "validation_dates": f"{dates[validation_start]}..{dates[first_test-1]}",
                      "test_dates": f"{dates[first_test]}..{dates[first_test+config.test_size-1]}",
                      "selected_method": selected, "selected_parameters": repr(config),
                      "gross_return": selected_summary["gross_return"], "net_return": selected_summary["cumulative_return"],
                      "benchmark_return": selected_summary["benchmark_return"], "volatility": selected_summary["annualized_volatility"],
                      "sharpe_ratio": selected_summary["sharpe"], "maximum_drawdown": selected_summary["maximum_drawdown"],
                      "turnover": selected_summary["turnover"], "costs": selected_summary["transaction_cost_impact"]})
        first_test += config.step_size; fold_number += 1
    if not folds: raise ValueError("insufficient history for portfolio folds")
    diagnostics = {
        "performance_by_regime": {regime: float(np.prod([1 + row["net_return"] for row in daily if row["regime"] == regime]) - 1)
                                  for regime in sorted({row["regime"] for row in daily})},
        "return_contribution_by_symbol": {symbol: float(sum(row["asset_contributions"][symbol] for row in daily)) for symbol in symbols},
        "largest_fold_share": max(abs(row["net_return"]) for row in folds) / sum(abs(row["net_return"]) for row in folds)
                              if any(row["net_return"] for row in folds) else 0.0,
    }
    return PortfolioResult(daily, audits, folds, comparisons, diagnostics=diagnostics)


def export_portfolio_results(base_path: str | Path, result: PortfolioResult) -> dict[str, Path]:
    base = Path(base_path); base.parent.mkdir(parents=True, exist_ok=True)
    paths = {"daily": base, "allocations": base.with_name(base.stem + "-allocations.csv"),
             "folds": base.with_name(base.stem + "-folds.csv"), "stress": base.with_name(base.stem + "-stress.csv")}
    datasets = {"daily": result.daily, "allocations": result.allocations, "folds": result.folds, "stress": result.stress}
    for key, rows in datasets.items():
        if not rows and key == "stress": continue
        with paths[key].open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    return paths


def portfolio_cli_data(seed: int = 7) -> tuple[dict[str, list[Bar]], list[Bar], dict[str, float], dict[str, str], dict[str, str]]:
    symbols = ("AAPL", "MSFT", "GOOG", "XOM")
    data = {symbol: synthetic_bars(360, seed + index) for index, symbol in enumerate(symbols)}
    return (data, synthetic_bars(360, seed + 20),
            {symbol: float(index + 1) for index, symbol in enumerate(symbols)},
            {"AAPL": "technology", "MSFT": "technology", "GOOG": "communications", "XOM": "energy"},
            {"AAPL": "growth", "MSFT": "growth", "GOOG": "growth", "XOM": "cyclical"})
