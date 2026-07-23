"""Phase 5 leakage-safe, offline machine-learning research.

Models predict research targets. They never submit orders or connect to a broker.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from .data import Bar, synthetic_bars
from .research import align_series

TARGET_NAMES = {"target", "target_direction", "target_rank", "forward_return", "actual_target"}


@dataclass(frozen=True, slots=True)
class MLConfig:
    task: str = "regression"
    horizon: int = 1
    train_size: int = 100
    validation_size: int = 30
    test_size: int = 30
    step_size: int = 30
    embargo: int = 0
    transaction_cost_bps: float = 10.0
    prediction_threshold: float = 0.0
    max_positions: int = 1
    use_pca: bool = False
    pca_components: int = 3
    max_features: int | None = None
    seed: int = 7
    expanding: bool = True

    def __post_init__(self) -> None:
        if self.task not in {"regression", "classification", "ranking"}:
            raise ValueError("task must be regression, classification, or ranking")
        if min(self.horizon, self.train_size, self.validation_size, self.test_size, self.step_size, self.max_positions) <= 0:
            raise ValueError("window sizes, horizon, and max_positions must be positive")
        if self.step_size < self.test_size or self.embargo < 0 or self.transaction_cost_bps < 0:
            raise ValueError("invalid step, embargo, or cost")
        if self.max_features is not None and self.max_features <= 0:
            raise ValueError("max_features must be positive")


@dataclass(frozen=True, slots=True)
class MLResearchResult:
    predictions: list[dict[str, Any]]
    fold_summaries: list[dict[str, Any]]
    model_audit: list[dict[str, Any]]
    aggregate_metrics: dict[str, float]
    feature_names: list[str]
    warnings: list[str] = field(default_factory=list)
    diagnostics: dict[str, Any] = field(default_factory=dict)


def _safe_std(values: np.ndarray) -> float:
    return float(values.std(ddof=1)) if len(values) > 1 else 0.0


def build_ml_dataset(data: dict[str, list[Bar]], benchmark: list[Bar], *, horizon: int = 1,
                     lookbacks: Sequence[int] = (3, 5, 10, 20)) -> tuple[list[dict[str, Any]], list[str]]:
    """Build point-in-time rows. Every feature ends at least one bar before row date."""
    if horizon <= 0 or not lookbacks or any(value < 2 for value in lookbacks):
        raise ValueError("invalid horizon or lookbacks")
    aligned = align_series(dict(data, __benchmark__=benchmark))
    symbols = sorted(symbol for symbol in aligned if symbol != "__benchmark__")
    if not symbols:
        raise ValueError("at least one symbol is required")
    benchmark_bars = aligned["__benchmark__"]
    benchmark_closes = np.asarray([bar.close for bar in benchmark_bars])
    benchmark_returns = benchmark_closes[1:] / benchmark_closes[:-1] - 1
    max_lookback = max(lookbacks)
    feature_names = ["lag_return_1"]
    feature_names += [f"momentum_{window}" for window in lookbacks]
    feature_names += ["rolling_volatility", "volume_mean", "volume_z", "relative_strength",
                      "rolling_beta", "rolling_correlation", "return_anomaly", "volume_anomaly",
                      "regime_bull", "regime_high_volatility"]
    rows: list[dict[str, Any]] = []
    for symbol in symbols:
        bars = aligned[symbol]
        closes = np.asarray([bar.close for bar in bars])
        volumes = np.asarray([bar.volume for bar in bars])
        returns = closes[1:] / closes[:-1] - 1
        for index in range(max_lookback + 1, len(bars) - horizon):
            # Row date is index; all features stop at index-1.
            end = index - 1
            history = returns[:end]
            recent = history[-max_lookback:]
            bench_recent = benchmark_returns[:end][-max_lookback:]
            volume_history = volumes[:index]
            volume_window = volume_history[-max_lookback:]
            market_variance = float(np.var(bench_recent, ddof=1))
            beta = 0.0 if market_variance == 0 else float(np.cov(recent, bench_recent, ddof=1)[0, 1] / market_variance)
            correlation = 0.0 if _safe_std(recent) == 0 or _safe_std(bench_recent) == 0 else float(np.corrcoef(recent, bench_recent)[0, 1])
            ret_scale, vol_scale = _safe_std(recent[:-1]), _safe_std(volume_window[:-1])
            ret_z = 0.0 if ret_scale == 0 else float((recent[-1] - recent[:-1].mean()) / ret_scale)
            volume_z = 0.0 if vol_scale == 0 else float((volume_window[-1] - volume_window[:-1].mean()) / vol_scale)
            values: dict[str, float] = {"lag_return_1": float(history[-1])}
            for window in lookbacks:
                values[f"momentum_{window}"] = float(closes[index - 1] / closes[index - 1 - window] - 1)
            volatility = _safe_std(recent)
            values.update(rolling_volatility=volatility, volume_mean=float(volume_window.mean()),
                          volume_z=volume_z,
                          relative_strength=float(np.prod(1 + recent) / np.prod(1 + bench_recent) - 1),
                          rolling_beta=beta, rolling_correlation=correlation,
                          return_anomaly=float(abs(ret_z) > 2), volume_anomaly=float(abs(volume_z) > 2),
                          regime_bull=float(recent.mean() >= 0), regime_high_volatility=float(volatility >= .02))
            forward = float(closes[index + horizon] / closes[index] - 1)
            row: dict[str, Any] = {"date": bars[index].timestamp.date().isoformat(), "symbol": symbol,
                                   "target_end_date": bars[index + horizon].timestamp.date().isoformat(),
                                   "forward_return": forward, "target_direction": int(forward > 0),
                                   "next_return": float(closes[index + 1] / closes[index] - 1),
                                   "benchmark_return": float(benchmark_closes[index + 1] / benchmark_closes[index] - 1),
                                   "regime": "bull" if recent.mean() >= 0 else "bear"}
            row.update(values)
            rows.append(row)
    # Cross-sectional ranks use forward outcomes, as targets only, never features.
    for date in sorted({row["date"] for row in rows}):
        daily = [row for row in rows if row["date"] == date]
        ordered = sorted(daily, key=lambda row: (row["forward_return"], row["symbol"]))
        denominator = max(len(ordered) - 1, 1)
        for rank, row in enumerate(ordered):
            row["target_rank"] = rank / denominator
    return sorted(rows, key=lambda row: (row["date"], row["symbol"])), feature_names


def feature_matrix(rows: Sequence[dict[str, Any]], feature_names: Sequence[str]) -> np.ndarray:
    if not feature_names or TARGET_NAMES.intersection(feature_names):
        raise ValueError("feature matrix cannot contain target columns")
    missing = [name for name in feature_names if any(name not in row for row in rows)]
    if missing:
        raise ValueError(f"missing features: {sorted(set(missing))}")
    matrix = np.asarray([[row[name] for name in feature_names] for row in rows], dtype=float)
    matrix[~np.isfinite(matrix)] = np.nan
    return matrix


def _target(rows: Sequence[dict[str, Any]], task: str) -> np.ndarray:
    name = {"regression": "forward_return", "classification": "target_direction", "ranking": "target_rank"}[task]
    return np.asarray([row[name] for row in rows], dtype=float)


def chronological_folds(rows: Sequence[dict[str, Any]], config: MLConfig) -> list[dict[str, list[dict[str, Any]]]]:
    dates = sorted({row["date"] for row in rows})
    required = config.train_size + config.validation_size + config.test_size + 2 * config.embargo
    if len(dates) < required:
        raise ValueError("insufficient dates for one ML fold")
    folds = []
    test_start_index = config.train_size + config.validation_size + 2 * config.embargo
    while test_start_index + config.test_size <= len(dates):
        validation_start = test_start_index - config.embargo - config.validation_size
        train_end = validation_start - config.embargo
        train_start = 0 if config.expanding else max(0, train_end - config.train_size)
        sections = {
            "train": (dates[train_start], dates[train_end - 1]),
            "validation": (dates[validation_start], dates[test_start_index - config.embargo - 1]),
            "test": (dates[test_start_index], dates[test_start_index + config.test_size - 1]),
        }
        fold: dict[str, list[dict[str, Any]]] = {}
        for name, (start, end) in sections.items():
            # Purge labels that finish outside their own section.
            fold[name] = [row for row in rows if start <= row["date"] <= end and row["target_end_date"] <= end]
        if all(fold.values()):
            folds.append(fold)
        test_start_index += config.step_size
    if not folds:
        raise ValueError("purging left no complete folds")
    return folds


def _models(task: str, seed: int) -> list[tuple[str, str, dict[str, Any]]]:
    if task == "classification":
        return [("majority_baseline", "majority", {}), ("logistic", "logistic", {"C": 1.0}),
                ("logistic", "logistic", {"C": .1})]
    return [("constant_baseline", "constant", {}), ("linear", "linear", {}),
            ("ridge", "ridge", {"alpha": 1.0}), ("ridge", "ridge", {"alpha": 10.0})]


class FrozenPipeline:
    """Small inspectable train-fitted preprocessing and baseline estimator."""
    def __init__(self, kind: str, parameters: dict[str, Any], config: MLConfig, feature_count: int):
        self.kind, self.parameters, self.config = kind, parameters, config
        self.feature_count = feature_count

    def _transform(self, matrix: np.ndarray, fitting: bool = False, target: np.ndarray | None = None) -> np.ndarray:
        values = np.asarray(matrix, dtype=float).copy()
        if fitting:
            self.imputation_values_ = np.nanmedian(values, axis=0)
            self.imputation_values_[~np.isfinite(self.imputation_values_)] = 0.0
        missing = ~np.isfinite(values)
        values[missing] = np.take(self.imputation_values_, np.where(missing)[1])
        if fitting:
            count = self.feature_count if self.config.max_features is None else min(self.config.max_features, self.feature_count)
            correlations = [abs(_correlation(values[:, index], target)) for index in range(values.shape[1])]
            self.selected_features_ = np.asarray(sorted(np.argsort(correlations)[-count:]), dtype=int)
        values = values[:, self.selected_features_]
        if fitting:
            self.scaler_mean_ = values.mean(axis=0); self.scaler_scale_ = values.std(axis=0)
            self.scaler_scale_[self.scaler_scale_ == 0] = 1.0
        values = (values - self.scaler_mean_) / self.scaler_scale_
        if self.config.use_pca:
            if fitting:
                _, _, vt = np.linalg.svd(values, full_matrices=False)
                self.pca_components_ = vt[:min(self.config.pca_components, values.shape[1])]
            values = values @ self.pca_components_.T
        return values

    def fit(self, matrix: np.ndarray, target: np.ndarray) -> "FrozenPipeline":
        y = np.asarray(target, dtype=float)
        x = self._transform(matrix, True, y)
        design = np.column_stack((np.ones(len(x)), x))
        if self.kind == "constant": self.constant_ = float(y.mean())
        elif self.kind == "majority": self.probability_ = float(y.mean()); self.classes_ = np.unique(y)
        elif self.kind == "linear": self.coef_ = np.linalg.lstsq(design, y, rcond=None)[0]
        elif self.kind == "ridge":
            penalty = np.eye(design.shape[1]) * float(self.parameters["alpha"]); penalty[0, 0] = 0
            self.coef_ = np.linalg.pinv(design.T @ design + penalty) @ design.T @ y
        elif self.kind == "logistic":
            if len(np.unique(y)) < 2: raise ValueError("logistic regression needs both classes")
            self.classes_ = np.unique(y); self.coef_ = np.zeros(design.shape[1])
            regularization = 1 / float(self.parameters["C"])
            for _ in range(800):
                probability = 1 / (1 + np.exp(-np.clip(design @ self.coef_, -30, 30)))
                gradient = design.T @ (probability - y) / len(y)
                gradient[1:] += regularization * self.coef_[1:] / len(y)
                self.coef_ -= .1 * gradient
        else: raise ValueError(f"unknown model kind: {self.kind}")
        return self

    def predict_proba(self, matrix: np.ndarray) -> np.ndarray:
        x = self._transform(matrix)
        if self.kind == "majority": probability = np.full(len(x), self.probability_)
        elif self.kind == "logistic": probability = 1 / (1 + np.exp(-np.clip(np.column_stack((np.ones(len(x)), x)) @ self.coef_, -30, 30)))
        else: raise ValueError("probabilities are classification-only")
        return np.column_stack((1 - probability, probability))

    def predict(self, matrix: np.ndarray) -> np.ndarray:
        x = self._transform(matrix)
        if self.kind == "constant": return np.full(len(x), self.constant_)
        if self.kind in {"majority", "logistic"}: return (self.predict_proba(matrix)[:, 1] >= .5).astype(int)
        return np.column_stack((np.ones(len(x)), x)) @ self.coef_


def _pipeline(model: str, config: MLConfig, feature_count: int, parameters: dict[str, Any]) -> FrozenPipeline:
    return FrozenPipeline(model, parameters, config, feature_count)


def _ranks(values: np.ndarray) -> np.ndarray:
    order = np.argsort(values, kind="mergesort"); ranks = np.empty(len(values), dtype=float); ranks[order] = np.arange(len(values))
    return ranks


def _correlation(left: np.ndarray, right: np.ndarray, ranked: bool = False) -> float:
    if ranked: left, right = _ranks(left), _ranks(right)
    return 0.0 if len(left) < 2 or np.std(left) == 0 or np.std(right) == 0 else float(np.corrcoef(left, right)[0, 1])


def regression_metrics(actual: Sequence[float], prediction: Sequence[float]) -> dict[str, float]:
    y, p = np.asarray(actual), np.asarray(prediction)
    if len(y) != len(p) or len(y) == 0:
        raise ValueError("metrics require equal non-empty arrays")
    residual = float(np.sum((y - p) ** 2)); total = float(np.sum((y - y.mean()) ** 2))
    return {"mse": float(np.mean((y - p) ** 2)), "mae": float(np.mean(np.abs(y - p))),
            "r2": 0.0 if total == 0 else 1 - residual / total,
            "pearson_ic": _correlation(y, p), "spearman_ic": _correlation(y, p, True)}


def classification_metrics(actual: Sequence[int], prediction: Sequence[int], probability: Sequence[float]) -> dict[str, float]:
    y, p, score = np.asarray(actual), np.asarray(prediction), np.asarray(probability)
    if not len(y) or len(y) != len(p) or len(y) != len(score):
        raise ValueError("metrics require equal non-empty arrays")
    tp, tn = np.sum((y == 1) & (p == 1)), np.sum((y == 0) & (p == 0))
    fp, fn = np.sum((y == 0) & (p == 1)), np.sum((y == 1) & (p == 0))
    precision, recall = tp / (tp + fp) if tp + fp else 0.0, tp / (tp + fn) if tp + fn else 0.0
    tnr = tn / (tn + fp) if tn + fp else 0.0
    if len(np.unique(y)) == 2:
        positive, negative = score[y == 1], score[y == 0]
        auc = float(np.mean([(a > b) + .5 * (a == b) for a in positive for b in negative]))
    else: auc = float("nan")
    return {"accuracy": float(np.mean(y == p)), "balanced_accuracy": float((recall + tnr) / 2),
            "precision": float(precision), "recall": float(recall),
            "f1": float(2 * precision * recall / (precision + recall)) if precision + recall else 0.0,
            "roc_auc": auc, "brier": float(np.mean((score - y) ** 2))}


def ranking_metrics(rows: Sequence[dict[str, Any]], predictions: Sequence[float]) -> dict[str, float]:
    enriched = [dict(row, prediction=float(prediction)) for row, prediction in zip(rows, predictions)]
    daily_ic, spreads, hits = [], [], []
    for date in sorted({row["date"] for row in enriched}):
        group = [row for row in enriched if row["date"] == date]
        if len(group) < 2:
            continue
        actual, predicted = [row["forward_return"] for row in group], [row["prediction"] for row in group]
        daily_ic.append(_correlation(np.asarray(actual), np.asarray(predicted), True))
        ordered = sorted(group, key=lambda row: row["prediction"])
        spread = ordered[-1]["forward_return"] - ordered[0]["forward_return"]
        spreads.append(float(spread)); hits.append(float(spread > 0))
    return {"daily_spearman": float(np.nanmean(daily_ic)) if daily_ic else 0.0,
            "top_minus_bottom": float(np.mean(spreads)) if spreads else 0.0,
            "hit_rate": float(np.mean(hits)) if hits else 0.0,
            "coverage": len(enriched) / len(rows) if rows else 0.0}


def _score(task: str, rows: Sequence[dict[str, Any]], pipeline: FrozenPipeline, features: Sequence[str]) -> tuple[float, dict[str, float]]:
    x, y = feature_matrix(rows, features), _target(rows, task)
    prediction = pipeline.predict(x)
    if task == "classification":
        probability = pipeline.predict_proba(x)[:, 1] if len(pipeline.classes_) == 2 else prediction.astype(float)
        metrics = classification_metrics(y.astype(int), prediction.astype(int), probability)
        return metrics["f1"], metrics
    metrics = regression_metrics(y, prediction)
    if task == "ranking":
        metrics.update(ranking_metrics(rows, prediction))
        return metrics["daily_spearman"], metrics
    return -metrics["mse"], metrics


def run_ml_research(data: dict[str, list[Bar]], benchmark: list[Bar], config: MLConfig = MLConfig(),
                    *, shuffle_training_targets: bool = False) -> MLResearchResult:
    rows, features = build_ml_dataset(data, benchmark, horizon=config.horizon)
    folds = chronological_folds(rows, config)
    predictions, summaries, audit = [], [], []
    coefficient_vectors: list[np.ndarray] = []
    previous_positions: dict[str, int] = {}
    for fold_number, fold in enumerate(folds, 1):
        x_train, y_train = feature_matrix(fold["train"], features), _target(fold["train"], config.task)
        if shuffle_training_targets:
            y_train = np.random.default_rng(config.seed + fold_number).permutation(y_train)
        candidates = []
        for name, model, parameters in _models(config.task, config.seed):
            pipeline = _pipeline(model, config, len(features), parameters)
            try:
                pipeline.fit(x_train, y_train)
                validation_score, validation_metrics = _score(config.task, fold["validation"], pipeline, features)
                status = "ok"
            except ValueError as error:
                validation_score, validation_metrics, status = -math.inf, {}, f"rejected: {error}"
            audit.append({"fold": fold_number, "model": name, "parameters": repr(parameters),
                          "validation_score": validation_score, "status": status})
            candidates.append((validation_score, name, repr(parameters), model, parameters))
        _, selected_name, _, selected_model, selected_parameters = max(candidates, key=lambda item: (item[0], item[1], item[2]))
        combined = fold["train"] + fold["validation"]
        frozen = _pipeline(selected_model, config, len(features), selected_parameters)
        frozen.fit(feature_matrix(combined, features), _target(combined, config.task))
        coefficients = getattr(frozen, "coef_", np.asarray([]))[1:]
        coefficient_vectors.append(np.asarray(coefficients, dtype=float))
        test_x, actual = feature_matrix(fold["test"], features), _target(fold["test"], config.task)
        raw_prediction = frozen.predict(test_x)
        if config.task == "classification" and len(frozen.classes_) == 2:
            scores = frozen.predict_proba(test_x)[:, 1]
        else:
            scores = raw_prediction.astype(float)
        if config.task == "classification":
            metrics = classification_metrics(actual.astype(int), raw_prediction.astype(int), scores)
            baseline_key = "majority_baseline"
        else:
            metrics = regression_metrics(actual, raw_prediction)
            if config.task == "ranking": metrics.update(ranking_metrics(fold["test"], raw_prediction))
            baseline_key = "constant_baseline"
        baseline_audit = next(row for row in audit if row["fold"] == fold_number and row["model"] == baseline_key)
        dates = sorted({row["date"] for row in fold["test"]})
        for date in dates:
            indices = [index for index, row in enumerate(fold["test"]) if row["date"] == date]
            if config.task == "ranking":
                selected_indices = set(sorted(indices, key=lambda index: scores[index], reverse=True)[:config.max_positions])
            else:
                selected_indices = {index for index in indices if scores[index] > (0.5 if config.task == "classification" else config.prediction_threshold)}
            for index in indices:
                row, symbol = fold["test"][index], fold["test"][index]["symbol"]
                position = int(index in selected_indices)
                turnover = abs(position - previous_positions.get(symbol, 0))
                cost = turnover * config.transaction_cost_bps / 10_000
                gross = position * row["next_return"]
                predictions.append({"date": row["date"], "symbol": symbol, "fold": fold_number,
                                    "actual_target": float(actual[index]), "prediction": float(raw_prediction[index]),
                                    "score": float(scores[index]), "selected_model": selected_name,
                                    "simulated_position": position, "turnover": turnover, "gross_return": gross,
                                    "transaction_cost": cost, "net_return": gross - cost,
                                    "benchmark_return": row["benchmark_return"], "regime": row["regime"]})
                previous_positions[symbol] = position
        summaries.append({"fold": fold_number, "selected_model": selected_name,
                          "selected_parameters": repr(selected_parameters), "baseline_validation_score": baseline_audit["validation_score"],
                          "selected_features": repr([features[index] for index in frozen.selected_features_]),
                          "coefficients": repr(coefficients.tolist()),
                          "test_start": fold["test"][0]["date"], "test_end": fold["test"][-1]["date"], **metrics})
    net = np.asarray([row["net_return"] for row in predictions])
    gross = np.asarray([row["gross_return"] for row in predictions])
    benchmark_daily = {}
    for row in predictions: benchmark_daily[row["date"]] = row["benchmark_return"]
    aggregate = {"net_return": float(np.prod(1 + net) - 1), "gross_return": float(np.prod(1 + gross) - 1),
                 "benchmark_return": float(np.prod(1 + np.asarray(list(benchmark_daily.values()))) - 1),
                 "turnover": float(sum(row["turnover"] for row in predictions)),
                 "transaction_cost": float(sum(row["transaction_cost"] for row in predictions))}
    aggregate["excess_vs_benchmark"] = aggregate["net_return"] - aggregate["benchmark_return"]
    source_rows = {(row["date"], row["symbol"]): row for row in rows}
    for label, rule in {
        "phase4_momentum_return": lambda row: row["momentum_20"] > 0,
        "phase4_mean_reversion_return": lambda row: row["lag_return_1"] < 0,
        "phase4_regime_rule_return": lambda row: row["regime"] == "bull",
    }.items():
        positions: dict[str, int] = {}; rule_returns = []
        for prediction in predictions:
            source = source_rows[(prediction["date"], prediction["symbol"])]
            position = int(rule(source)); turnover = abs(position - positions.get(prediction["symbol"], 0))
            rule_returns.append(position * source["next_return"] - turnover * config.transaction_cost_bps / 10_000)
            positions[prediction["symbol"]] = position
        aggregate[label] = float(np.prod(1 + np.asarray(rule_returns)) - 1)
    for summary in summaries:
        fold_rows = [row for row in predictions if row["fold"] == summary["fold"]]
        summary["gross_strategy_return"] = float(np.prod([1 + row["gross_return"] for row in fold_rows]) - 1)
        summary["net_strategy_return"] = float(np.prod([1 + row["net_return"] for row in fold_rows]) - 1)
        summary["transaction_cost"] = float(sum(row["transaction_cost"] for row in fold_rows))
    regime_performance = {regime: float(np.prod([1 + row["net_return"] for row in predictions if row["regime"] == regime]) - 1)
                          for regime in sorted({row["regime"] for row in predictions})}
    symbol_performance = {symbol: float(np.prod([1 + row["net_return"] for row in predictions if row["symbol"] == symbol]) - 1)
                          for symbol in sorted({row["symbol"] for row in predictions})}
    cost_sensitivity = {}
    for bps in (0, 5, 10, 25, 50):
        cost_sensitivity[str(bps)] = float(np.prod([1 + row["gross_return"] - row["turnover"] * bps / 10_000 for row in predictions]) - 1)
    fold_returns = [summary["net_strategy_return"] for summary in summaries]
    feature_stability = []
    for left, right in zip(coefficient_vectors, coefficient_vectors[1:]):
        feature_stability.append(_correlation(left, right) if len(left) == len(right) and len(left) else 0.0)
    diagnostics = {"performance_by_regime": regime_performance, "performance_by_symbol": symbol_performance,
                   "prediction_mean": float(np.mean([row["prediction"] for row in predictions])),
                   "prediction_std": float(np.std([row["prediction"] for row in predictions])),
                   "cost_sensitivity": cost_sensitivity,
                   "mean_coefficient_stability": float(np.mean(feature_stability)) if feature_stability else 0.0,
                   "largest_fold_share": max(map(abs, fold_returns)) / sum(map(abs, fold_returns)) if any(fold_returns) else 0.0}
    warnings = ["Model comparisons involve multiple testing and may be affected by data snooping.",
                "Feature coefficients or importances are associations, not proof of causation."]
    return MLResearchResult(predictions, summaries, audit, aggregate, features, warnings, diagnostics)


def permutation_sanity_check(data: dict[str, list[Bar]], benchmark: list[Bar], config: MLConfig) -> dict[str, float]:
    normal = run_ml_research(data, benchmark, config)
    shuffled = run_ml_research(data, benchmark, config, shuffle_training_targets=True)
    return {"normal_net_return": normal.aggregate_metrics["net_return"],
            "shuffled_net_return": shuffled.aggregate_metrics["net_return"]}


def export_ml_results(base_path: str | Path, result: MLResearchResult) -> dict[str, Path]:
    base = Path(base_path)
    base.parent.mkdir(parents=True, exist_ok=True)
    paths = {"predictions": base, "folds": base.with_name(base.stem + "-folds.csv"),
             "audit": base.with_name(base.stem + "-model-audit.csv")}
    for key, rows in (("predictions", result.predictions), ("folds", result.fold_summaries), ("audit", result.model_audit)):
        if not rows:
            raise ValueError(f"cannot export empty {key}")
        with paths[key].open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
    return paths


def ml_research_cli(seed: int = 7, output: str | None = None, task: str = "regression") -> MLResearchResult:
    symbols = {symbol: synthetic_bars(320, seed=seed + index) for index, symbol in enumerate(("AAPL", "MSFT", "GOOG"))}
    result = run_ml_research(symbols, synthetic_bars(320, seed=seed + 20),
                             MLConfig(task=task, seed=seed, train_size=120, validation_size=40, test_size=30, step_size=30))
    if output: export_ml_results(output, result)
    return result
