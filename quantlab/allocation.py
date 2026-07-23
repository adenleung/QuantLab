"""Inspectable long-only portfolio allocation and risk calculations."""
from __future__ import annotations

import math
from typing import Mapping, Sequence

import numpy as np


def regularize_covariance(returns: Sequence[Sequence[float]], shrinkage: float = .1) -> np.ndarray:
    matrix = np.asarray(returns, dtype=float)
    if matrix.ndim != 2 or matrix.shape[0] < 2 or matrix.shape[1] < 1 or not np.all(np.isfinite(matrix)):
        raise ValueError("returns must be a finite matrix with at least two rows")
    if not 0 <= shrinkage <= 1:
        raise ValueError("shrinkage must be between zero and one")
    covariance = np.cov(matrix, rowvar=False, ddof=1)
    covariance = np.atleast_2d(covariance)
    diagonal = np.diag(np.diag(covariance))
    result = (1 - shrinkage) * covariance + shrinkage * diagonal
    return result + np.eye(result.shape[0]) * 1e-10


def validate_weights(weights: Mapping[str, float], *, tolerance: float = 1e-8) -> None:
    if not weights or "CASH" not in weights:
        raise ValueError("weights must include CASH")
    values = np.asarray(list(weights.values()), dtype=float)
    if not np.all(np.isfinite(values)) or np.any(values < -tolerance):
        raise ValueError("weights must be finite and long-only")
    if not math.isclose(float(values.sum()), 1.0, abs_tol=tolerance):
        raise ValueError("weights must sum to one")


def constrain_weights(risky: Sequence[float], symbols: Sequence[str], *, max_weight: float = 1.0,
                      min_cash: float = 0.0, max_cash: float = 1.0,
                      sectors: Mapping[str, str] | None = None, max_sector: float = 1.0,
                      clusters: Mapping[str, str] | None = None, max_cluster: float = 1.0) -> dict[str, float]:
    values = np.asarray(risky, dtype=float)
    if len(values) != len(symbols) or not np.all(np.isfinite(values)) or np.any(values < 0):
        raise ValueError("invalid risky weights")
    if not 0 < max_weight <= 1 or not 0 <= min_cash <= max_cash <= 1:
        raise ValueError("invalid weight or cash limits")
    if values.sum() == 0:
        if max_cash < 1: raise ValueError("zero risky allocation violates maximum cash")
        result = {symbol: 0.0 for symbol in symbols}; result["CASH"] = 1.0
        validate_weights(result); return result
    values = values / values.sum()
    risky_budget = 1 - min_cash
    values *= risky_budget
    # Iterative capped-simplex projection; any unallocatable remainder stays cash.
    for _ in range(20):
        previous = values.copy()
        values = np.minimum(values, max_weight)
        for metadata, limit in ((sectors, max_sector), (clusters, max_cluster)):
            if metadata:
                for group in set(metadata.get(symbol, symbol) for symbol in symbols):
                    indices = [i for i, symbol in enumerate(symbols) if metadata.get(symbol, symbol) == group]
                    total = values[indices].sum()
                    if total > limit: values[indices] *= limit / total
        remainder = risky_budget - values.sum()
        capacity = np.maximum(max_weight - values, 0)
        if remainder > 1e-12 and capacity.sum() > 0: values += remainder * capacity / capacity.sum()
        if np.max(np.abs(values - previous)) < 1e-12: break
    cash = 1 - float(values.sum())
    if cash > max_cash + 1e-8:
        needed = cash - max_cash; capacity = np.maximum(max_weight - values, 0)
        if capacity.sum() + 1e-12 < needed: raise ValueError("constraints cannot satisfy maximum cash")
        values += needed * capacity / capacity.sum(); cash = max_cash
    result = {symbol: float(value) for symbol, value in zip(symbols, values)}; result["CASH"] = float(cash)
    validate_weights(result); return result


def allocate(method: str, returns: Sequence[Sequence[float]], symbols: Sequence[str], *,
             market_caps: Mapping[str, float] | None = None, signals: Mapping[str, float] | None = None,
             shrinkage: float = .1, **constraints: object) -> dict[str, float]:
    matrix = np.asarray(returns, dtype=float)
    if matrix.ndim != 2 or matrix.shape[1] != len(symbols) or not np.all(np.isfinite(matrix)):
        raise ValueError("returns and symbols do not align")
    count = len(symbols)
    if method == "cash": raw = np.zeros(count)
    elif method == "equal_weight": raw = np.ones(count)
    elif method == "market_cap":
        if market_caps is None or any(symbol not in market_caps or not np.isfinite(market_caps[symbol]) or market_caps[symbol] <= 0 for symbol in symbols):
            raise ValueError("positive point-in-time market caps are required")
        raw = np.asarray([market_caps[symbol] for symbol in symbols])
    elif method == "inverse_volatility":
        volatility = matrix.std(axis=0, ddof=1); raw = np.divide(1, volatility, out=np.ones(count), where=volatility > 1e-12)
    elif method == "minimum_variance":
        covariance = regularize_covariance(matrix, shrinkage)
        try: raw = np.maximum(np.linalg.pinv(covariance) @ np.ones(count), 0)
        except np.linalg.LinAlgError: raw = np.ones(count)
        if raw.sum() <= 1e-12: raw = np.ones(count)
    elif method == "risk_parity":
        covariance = regularize_covariance(matrix, shrinkage); raw = np.ones(count) / count
        for _ in range(500):
            marginal = covariance @ raw; contribution = raw * marginal
            target = float(contribution.sum()) / count
            updated = raw * np.sqrt(np.divide(target, contribution, out=np.ones(count), where=contribution > 1e-14))
            updated /= updated.sum()
            if np.max(np.abs(updated - raw)) < 1e-10: raw = updated; break
            raw = updated
    elif method == "signal_weighted":
        if signals is None: raise ValueError("signals are required")
        raw = np.asarray([max(float(signals.get(symbol, 0)), 0) for symbol in symbols])
    else: raise ValueError(f"unsupported allocation method: {method}")
    return constrain_weights(raw, symbols, **constraints)


def volatility_target(weights: Mapping[str, float], covariance: np.ndarray, *, target: float,
                      periods_per_year: int = 252, minimum_risky: float = 0.0,
                      maximum_risky: float = 1.0) -> tuple[dict[str, float], dict[str, float]]:
    validate_weights(weights)
    symbols = [symbol for symbol in weights if symbol != "CASH"]
    risky = np.asarray([weights[symbol] for symbol in symbols]); covariance = np.asarray(covariance, dtype=float)
    if covariance.shape != (len(symbols), len(symbols)) or target <= 0 or not 0 <= minimum_risky <= maximum_risky <= 1:
        raise ValueError("invalid volatility-target inputs")
    estimated = math.sqrt(max(float(risky @ covariance @ risky), 0)) * math.sqrt(periods_per_year)
    current_risky = float(risky.sum())
    scale = 1.0 if estimated == 0 else min(target / estimated, 1.0)  # no leverage
    desired = min(max(current_risky * scale, minimum_risky), maximum_risky, current_risky)
    adjusted = risky * (desired / current_risky) if current_risky else risky
    result = {symbol: float(value) for symbol, value in zip(symbols, adjusted)}; result["CASH"] = 1 - float(adjusted.sum())
    validate_weights(result)
    return result, {"target_volatility": target, "estimated_volatility": estimated, "scale": scale}


def risk_contributions(weights: Mapping[str, float], covariance: np.ndarray) -> dict[str, object]:
    validate_weights(weights); symbols = [symbol for symbol in weights if symbol != "CASH"]
    risky = np.asarray([weights[symbol] for symbol in symbols]); covariance = np.asarray(covariance, dtype=float)
    variance = float(risky @ covariance @ risky); volatility = math.sqrt(max(variance, 0))
    marginal = covariance @ risky / volatility if volatility > 0 else np.zeros(len(risky))
    component = risky * marginal; percentage = component / volatility if volatility > 0 else np.zeros(len(risky))
    asset_volatility = np.sqrt(np.maximum(np.diag(covariance), 0))
    diversification = float(risky @ asset_volatility / volatility) if volatility > 0 else 0.0
    return {"symbols": symbols, "marginal": marginal.tolist(), "component": component.tolist(),
            "percentage": percentage.tolist(), "asset_volatility": asset_volatility.tolist(),
            "portfolio_volatility": volatility, "diversification_ratio": diversification,
            "maximum_weight": float(max(weights.values())), "herfindahl_index": float(sum(value ** 2 for value in weights.values()))}
