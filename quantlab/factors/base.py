"""Interpretable point-in-time factor definitions; higher scores are preferred."""
from __future__ import annotations

import math
from typing import Mapping, Sequence

import numpy as np

FACTOR_NAMES = ("momentum", "sector_relative_momentum", "reversal", "value", "quality", "size", "low_volatility", "liquidity",
                "value_quality", "momentum_quality", "defensive_quality", "multi_factor")


def calculate_factor(name: str, prices: Sequence[float], volumes: Sequence[float], *, benchmark_prices: Sequence[float] | None = None,
                     fundamentals: Mapping[str, float] | None = None, market_cap: float | None = None,
                     lookback: int = 20, skip: int = 1, short_lookback: int = 5) -> tuple[float | None, dict[str, float]]:
    prices = np.asarray(prices, dtype=float); volumes = np.asarray(volumes, dtype=float)
    if len(prices) != len(volumes) or not np.all(np.isfinite(prices)) or np.any(prices <= 0) or np.any(volumes < 0):
        raise ValueError("prices and volumes must be aligned and valid")
    if lookback < 2 or skip < 0 or len(prices) < lookback + skip + 2: return None, {}
    returns = prices[1:] / prices[:-1] - 1; completed = returns[:-1]  # shift by one completed bar
    window = completed[-lookback:]; recent = completed[-short_lookback:]
    benchmark = None
    if benchmark_prices is not None:
        benchmark_prices = np.asarray(benchmark_prices, dtype=float)
        benchmark = benchmark_prices[1:] / benchmark_prices[:-1] - 1
        benchmark = benchmark[:-1][-lookback:]
    momentum = float(prices[-skip-2] / prices[-skip-lookback-2] - 1)
    relative = momentum - (float(np.prod(1 + benchmark) - 1) if benchmark is not None and len(benchmark) == lookback else 0)
    reversal = -float(completed[-1]); moving_average_distance = -float(prices[-2] / prices[-lookback-2:-2].mean() - 1)
    scale = float(window.std(ddof=1)); return_z = 0.0 if scale == 0 else -float((completed[-1] - window.mean()) / scale)
    downside = float(np.sqrt(np.mean(np.minimum(window, 0) ** 2)))
    beta = 0.0
    if benchmark is not None and len(benchmark) == len(window) and np.var(benchmark, ddof=1) > 0: beta = float(np.cov(window, benchmark, ddof=1)[0, 1] / np.var(benchmark, ddof=1))
    curve = np.cumprod(1 + window); drawdown = float(np.min(curve / np.maximum.accumulate(curve) - 1))
    dollar_volume = float(np.mean(prices[-lookback-1:-1] * volumes[-lookback-1:-1]))
    amihud = float(np.mean(np.abs(window) / np.maximum(prices[-lookback-1:-1] * volumes[-lookback-1:-1], 1)))
    zero_frequency = float(np.mean(window == 0)); volume_stability = -float(np.std(volumes[-lookback-1:-1], ddof=1) / max(np.mean(volumes[-lookback-1:-1]), 1))
    details = {"short_momentum": float(np.prod(1 + recent) - 1), "momentum": momentum, "relative_momentum": relative,
               "reversal": reversal, "moving_average_distance": moving_average_distance, "return_z_reversal": return_z,
               "realized_volatility": scale, "downside_volatility": downside, "beta": beta, "trailing_drawdown": drawdown,
               "dollar_volume": dollar_volume, "amihud": amihud, "zero_return_frequency": zero_frequency, "volume_stability": volume_stability}
    fundamental = fundamentals or {}
    cap = market_cap if market_cap is not None else fundamental.get("market_cap")
    value_parts = []
    if cap is not None and cap > 0:
        for key in ("book_equity", "earnings", "sales", "cash_flow"):
            if key in fundamental and np.isfinite(fundamental[key]): value_parts.append(float(fundamental[key] / cap))
    value = float(np.mean(value_parts)) if value_parts else None
    quality_parts = []
    for key, direction in (("profitability", 1), ("roe", 1), ("gross_profitability", 1), ("operating_margin", 1),
                           ("earnings_stability", 1), ("accruals", -1), ("leverage", -1)):
        if key in fundamental and np.isfinite(fundamental[key]): quality_parts.append(direction * float(fundamental[key]))
    quality = float(np.mean(quality_parts)) if quality_parts else None
    size = -math.log(cap) if cap is not None and cap > 0 else None
    low_volatility = -float(np.mean((scale, downside, max(beta, 0), abs(drawdown))))
    liquidity = math.log(max(dollar_volume, 1)) - amihud - zero_frequency + volume_stability
    base = {"momentum": relative, "sector_relative_momentum": relative, "reversal": float(np.mean((reversal, moving_average_distance, return_z))),
            "value": value, "quality": quality, "size": size, "low_volatility": low_volatility, "liquidity": liquidity}
    details.update({key: value_item for key, value_item in base.items() if value_item is not None})
    combinations = {"value_quality": ("value", "quality"), "momentum_quality": ("momentum", "quality"),
                    "defensive_quality": ("low_volatility", "quality"),
                    "multi_factor": ("momentum", "value", "quality", "low_volatility", "liquidity")}
    if name in combinations:
        items = [base[key] for key in combinations[name] if base[key] is not None]
        return (float(np.mean(items)) if len(items) == len(combinations[name]) else None), details
    if name not in base: raise ValueError(f"unsupported factor: {name}")
    return base[name], details
