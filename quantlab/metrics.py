from __future__ import annotations

import math


def calculate_metrics(equity: list[float], periods_per_year: int = 252) -> dict[str, float]:
    if len(equity) < 2 or any(value <= 0 for value in equity):
        raise ValueError("equity curve needs at least two positive observations")
    returns = [current / previous - 1 for previous, current in zip(equity, equity[1:])]
    total_return = equity[-1] / equity[0] - 1
    years = (len(equity) - 1) / periods_per_year
    annualized_return = (equity[-1] / equity[0]) ** (1 / years) - 1 if years > 0 else 0.0
    mean = sum(returns) / len(returns)
    variance = sum((item - mean) ** 2 for item in returns) / max(1, len(returns) - 1)
    volatility = math.sqrt(variance) * math.sqrt(periods_per_year)
    sharpe = mean / math.sqrt(variance) * math.sqrt(periods_per_year) if variance > 0 else 0.0
    peak = equity[0]
    max_drawdown = 0.0
    for value in equity:
        peak = max(peak, value)
        max_drawdown = min(max_drawdown, value / peak - 1)
    return {
        "total_return": total_return,
        "annualized_return": annualized_return,
        "annualized_volatility": volatility,
        "sharpe_ratio": sharpe,
        "max_drawdown": max_drawdown,
    }

