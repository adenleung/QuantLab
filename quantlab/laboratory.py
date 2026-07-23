"""Leakage-safe, deterministic strategy laboratory for offline education."""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .data import Bar
from .research import risk_metrics


@dataclass(frozen=True, slots=True)
class StrategyCandidate:
    name: str
    parameters: dict[str, float | int]


@dataclass(frozen=True, slots=True)
class WalkForwardFold:
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    candidate: StrategyCandidate
    training_score: float
    test_return: float
    gross_test_return: float
    transaction_cost: float


@dataclass(frozen=True, slots=True)
class LaboratoryResult:
    folds: list[WalkForwardFold]
    daily_results: list[dict[str, Any]]
    metrics: dict[str, float]


def default_candidates() -> list[StrategyCandidate]:
    """Transparent rules only: no ML, fitting model, or autonomous execution."""
    return [
        StrategyCandidate("momentum", {"lookback": lookback, "threshold": 0.0})
        for lookback in (5, 10, 20)
    ] + [
        StrategyCandidate("mean_reversion", {"lookback": lookback, "z_threshold": -1.0})
        for lookback in (5, 10, 20)
    ] + [
        StrategyCandidate("moving_average", {"fast": fast, "slow": slow})
        for fast, slow in ((5, 20), (10, 30), (20, 50))
    ]


def _required_history(candidate: StrategyCandidate) -> int:
    if candidate.name in {"momentum", "mean_reversion"}:
        required = int(candidate.parameters["lookback"])
        if required < 2:
            raise ValueError("lookback must be at least 2")
        return required
    if candidate.name == "moving_average":
        fast, slow = int(candidate.parameters["fast"]), int(candidate.parameters["slow"])
        if not 1 <= fast < slow:
            raise ValueError("moving-average windows require 1 <= fast < slow")
        return slow
    raise ValueError(f"unsupported strategy: {candidate.name}")


def strategy_signal(closes: Sequence[float], candidate: StrategyCandidate) -> int:
    """Return a long/cash position using only the supplied, completed closes."""
    prices = np.asarray(closes, dtype=float)
    required = _required_history(candidate)
    if len(prices) < required or np.any(prices <= 0) or not np.all(np.isfinite(prices)):
        return 0
    if candidate.name == "momentum":
        momentum = prices[-1] / prices[-required] - 1
        return int(momentum > float(candidate.parameters.get("threshold", 0.0)))
    if candidate.name == "mean_reversion":
        window = prices[-required:]
        scale = float(window.std(ddof=1)) if required > 1 else 0.0
        z_score = 0.0 if scale == 0 else float((window[-1] - window.mean()) / scale)
        return int(z_score < float(candidate.parameters.get("z_threshold", -1.0)))
    fast, slow = int(candidate.parameters["fast"]), int(candidate.parameters["slow"])
    if not 1 <= fast < slow:
        raise ValueError("moving-average windows require 1 <= fast < slow")
    return int(prices[-fast:].mean() > prices[-slow:].mean())


def _simulate_range(bars: list[Bar], candidate: StrategyCandidate, start: int, end: int,
                    transaction_cost_bps: float) -> list[dict[str, Any]]:
    """Signals at t-1 earn t returns; test observations never influence their own signals."""
    if transaction_cost_bps < 0:
        raise ValueError("transaction_cost_bps cannot be negative")
    closes = np.asarray([bar.close for bar in bars], dtype=float)
    position = 0
    rows = []
    for index in range(start, end):
        desired = strategy_signal(closes[:index], candidate)
        turnover = abs(desired - position)
        cost = turnover * transaction_cost_bps / 10_000
        gross_return = desired * (closes[index] / closes[index - 1] - 1)
        benchmark_return = closes[index] / closes[index - 1] - 1
        rows.append({"date": bars[index].timestamp.date().isoformat(), "position": desired,
                     "gross_return": float(gross_return), "cost": float(cost),
                     "net_return": float(gross_return - cost), "benchmark_return": float(benchmark_return)})
        position = desired
    return rows


def evaluate_candidate(bars: list[Bar], candidate: StrategyCandidate, start: int, end: int,
                       transaction_cost_bps: float = 0.0) -> dict[str, float]:
    if not 1 <= start < end <= len(bars):
        raise ValueError("invalid evaluation range")
    rows = _simulate_range(bars, candidate, start, end, transaction_cost_bps)
    net = [row["net_return"] for row in rows]
    gross = [row["gross_return"] for row in rows]
    metrics = risk_metrics(net)
    metrics.update(net_return=float(np.prod(1 + np.asarray(net)) - 1),
                   gross_return=float(np.prod(1 + np.asarray(gross)) - 1),
                   transaction_cost=float(sum(row["cost"] for row in rows)))
    return metrics


def walk_forward_test(bars: list[Bar], candidates: Sequence[StrategyCandidate] | None = None,
                      *, train_size: int = 126, test_size: int = 21, step_size: int | None = None,
                      transaction_cost_bps: float = 10.0, expanding: bool = True) -> LaboratoryResult:
    candidates = list(candidates or default_candidates())
    step = test_size if step_size is None else step_size
    if not candidates or train_size < 2 or test_size <= 0 or step < test_size or transaction_cost_bps < 0:
        raise ValueError("invalid walk-forward configuration")
    if len(bars) < train_size + test_size:
        raise ValueError("insufficient bars for one train/test fold")
    if any(left.timestamp >= right.timestamp for left, right in zip(bars, bars[1:])):
        raise ValueError("bars must be strictly chronological")
    folds, daily = [], []
    test_start = train_size
    while test_start + test_size <= len(bars):
        train_start = 0 if expanding else test_start - train_size
        scores = []
        for candidate in candidates:
            required = _required_history(candidate)
            if required >= test_start - train_start:
                score = -math.inf
            else:
                score = evaluate_candidate(bars, candidate, train_start + max(1, required), test_start,
                                           transaction_cost_bps)["sharpe"]
            scores.append((score, candidate.name, repr(sorted(candidate.parameters.items())), candidate))
        score, _, _, selected = max(scores, key=lambda item: (item[0], item[1], item[2]))
        if not math.isfinite(score):
            raise ValueError("training windows are too short for all candidates")
        test_rows = _simulate_range(bars, selected, test_start, test_start + test_size, transaction_cost_bps)
        gross = float(np.prod([1 + row["gross_return"] for row in test_rows]) - 1)
        net = float(np.prod([1 + row["net_return"] for row in test_rows]) - 1)
        cost = float(sum(row["cost"] for row in test_rows))
        fold_number = len(folds) + 1
        daily.extend(dict(row, fold=fold_number, strategy=selected.name,
                          parameters=repr(selected.parameters)) for row in test_rows)
        folds.append(WalkForwardFold(
            bars[train_start].timestamp.date().isoformat(), bars[test_start - 1].timestamp.date().isoformat(),
            bars[test_start].timestamp.date().isoformat(), bars[test_start + test_size - 1].timestamp.date().isoformat(),
            selected, float(score), net, gross, cost,
        ))
        test_start += step
    net_returns = [row["net_return"] for row in daily]
    benchmark_return = float(np.prod(1 + np.asarray([row["benchmark_return"] for row in daily])) - 1)
    out_of_sample_return = float(np.prod(1 + np.asarray(net_returns)) - 1)
    metrics = risk_metrics(net_returns)
    metrics.update(out_of_sample_return=out_of_sample_return,
                   gross_out_of_sample_return=float(np.prod(1 + np.asarray([row["gross_return"] for row in daily])) - 1),
                   benchmark_out_of_sample_return=benchmark_return,
                   excess_return_vs_benchmark=out_of_sample_return - benchmark_return,
                   total_transaction_cost=float(sum(row["cost"] for row in daily)), folds=float(len(folds)))
    return LaboratoryResult(folds, daily, metrics)


def export_laboratory_results(path: str | Path, result: LaboratoryResult) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    fields = ["date", "fold", "strategy", "parameters", "position", "gross_return", "cost", "net_return", "benchmark_return"]
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows({field: row[field] for field in fields} for row in result.daily_results)
