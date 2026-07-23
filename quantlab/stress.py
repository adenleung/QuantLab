"""Deterministic portfolio stress scenarios. Results are estimates, not forecasts."""
from __future__ import annotations

from typing import Mapping

from .allocation import validate_weights


def stress_test(weights: Mapping[str, float], sectors: Mapping[str, str] | None = None,
                *, loss_control: float = -.15) -> list[dict[str, object]]:
    validate_weights(weights); symbols = [symbol for symbol in weights if symbol != "CASH"]
    sector = sectors or {}
    first = symbols[0]
    scenarios: dict[str, dict[str, float]] = {
        "broad_market_crash": {symbol: -.30 for symbol in symbols},
        "volatility_spike": {symbol: (-.12 if index % 2 == 0 else .05) for index, symbol in enumerate(symbols)},
        "correlation_one": {symbol: -.20 for symbol in symbols},
        "one_asset_shock": {symbol: (-.50 if symbol == first else 0.0) for symbol in symbols},
        "sector_shock": {symbol: (-.35 if sector.get(symbol) == sector.get(first) else 0.0) for symbol in symbols},
        "missing_stale_prices": {symbol: 0.0 for symbol in symbols},
        "liquidity_cost_increase": {symbol: -.02 for symbol in symbols},
        "prolonged_drawdown": {symbol: -.25 for symbol in symbols},
        "rapid_recovery": {symbol: .25 for symbol in symbols},
    }
    output = []
    for scenario, shocks in scenarios.items():
        loss = sum(weights[symbol] * shocks[symbol] for symbol in symbols)
        response = "freeze_stale_assets" if scenario == "missing_stale_prices" else ("reduce_risk_to_cash" if loss <= loss_control else "no_control_triggered")
        ending = {symbol: weights[symbol] * (1 + shocks[symbol]) / (1 + loss) for symbol in symbols}
        ending["CASH"] = weights["CASH"] / (1 + loss)
        if response == "reduce_risk_to_cash":
            for symbol in symbols: ending[symbol] *= .5
            ending["CASH"] = 1 - sum(ending[symbol] for symbol in symbols)
        for symbol in symbols + ["CASH"]:
            shock = 0.0 if symbol == "CASH" else shocks[symbol]
            output.append({"scenario": scenario, "symbol": symbol, "starting_weight": weights[symbol], "shock": shock,
                           "loss_contribution": 0.0 if symbol == "CASH" else weights[symbol] * shock,
                           "ending_weight": ending[symbol], "portfolio_loss": loss, "drawdown": min(loss, 0.0),
                           "control_response": response})
    return output
