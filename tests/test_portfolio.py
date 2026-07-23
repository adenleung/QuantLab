from __future__ import annotations

import csv
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from quantlab.allocation import (allocate, constrain_weights, regularize_covariance, risk_contributions,
                                 validate_weights, volatility_target)
from quantlab.data import Bar, synthetic_bars
from quantlab.portfolio import (METHODS, PortfolioConfig, aligned_return_data, export_portfolio_results,
                                performance_summary, run_portfolio_research, simulate_method)
from quantlab.stress import stress_test


def sample(count=180):
    data = {name: synthetic_bars(count, index + 2) for index, name in enumerate(("A", "B", "C", "D"))}
    return data, synthetic_bars(count, 20)


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.symbols = ["A", "B", "C", "D"]
        rng = np.random.default_rng(3)
        self.returns = rng.normal([.001, .0005, .0002, 0], [.01, .02, .015, .005], (100, 4))
        self.constraints = dict(max_weight=.5, min_cash=.05, max_cash=1.0)

    def config(self, **changes):
        values = dict(train_size=60, validation_size=20, test_size=20, step_size=20,
                      minimum_history=20, estimation_window=60)
        values.update(changes); return PortfolioConfig(**values)

    def test_weight_normalization(self):
        weights = constrain_weights([1, 2, 3, 4], self.symbols, **self.constraints)
        self.assertAlmostEqual(sum(weights.values()), 1); validate_weights(weights)

    def test_invalid_weights_and_inputs(self):
        with self.assertRaises(ValueError): validate_weights({"A": .5, "CASH": .6})
        with self.assertRaises(ValueError): constrain_weights([np.nan], ["A"])

    def test_equal_weight_allocation(self):
        weights = allocate("equal_weight", self.returns, self.symbols, **self.constraints)
        self.assertTrue(all(abs(weights[s] - weights["A"]) < 1e-10 for s in self.symbols))

    def test_market_cap_allocation(self):
        weights = allocate("market_cap", self.returns, self.symbols, market_caps={s: i + 1 for i, s in enumerate(self.symbols)}, **self.constraints)
        self.assertGreater(weights["D"], weights["A"])

    def test_inverse_volatility_allocation(self):
        weights = allocate("inverse_volatility", self.returns, self.symbols, **self.constraints)
        self.assertGreater(weights["D"], weights["B"])

    def test_minimum_variance_allocation(self):
        weights = allocate("minimum_variance", self.returns, self.symbols, **self.constraints)
        validate_weights(weights); self.assertGreater(weights["D"], 0)

    def test_risk_parity_convergence(self):
        weights = allocate("risk_parity", self.returns, self.symbols, **self.constraints)
        contribution = risk_contributions(weights, regularize_covariance(self.returns))["percentage"]
        self.assertLess(np.std(contribution), .15)

    def test_signal_and_cash_allocations(self):
        signal = allocate("signal_weighted", self.returns, self.symbols, signals={"A": 1, "B": 0}, **self.constraints)
        cash = allocate("cash", self.returns, self.symbols, **self.constraints)
        self.assertGreater(signal["A"], signal["B"]); self.assertEqual(cash["CASH"], 1)

    def test_covariance_regularization(self):
        covariance = regularize_covariance(np.column_stack((np.arange(20), np.arange(20))), .5)
        self.assertTrue(np.all(np.linalg.eigvalsh(covariance) > 0))

    def test_training_only_covariance(self):
        original = regularize_covariance(self.returns[:60]); changed = self.returns.copy(); changed[60:] *= 100
        np.testing.assert_allclose(original, regularize_covariance(changed[:60]))

    def test_long_only_and_max_position(self):
        weights = allocate("minimum_variance", self.returns, self.symbols, max_weight=.3, min_cash=.05)
        self.assertGreaterEqual(min(weights.values()), 0); self.assertLessEqual(max(weights[s] for s in self.symbols), .30000001)

    def test_cash_limits(self):
        weights = constrain_weights([1, 1, 1, 1], self.symbols, max_weight=.3, min_cash=.2, max_cash=.3)
        self.assertGreaterEqual(weights["CASH"], .2 - 1e-10); self.assertLessEqual(weights["CASH"], .3 + 1e-10)

    def test_sector_and_cluster_limits(self):
        metadata = {"A": "tech", "B": "tech", "C": "other", "D": "other"}
        weights = constrain_weights([5, 5, 1, 1], self.symbols, max_weight=.5, min_cash=.1, sectors=metadata, max_sector=.5, clusters=metadata, max_cluster=.5)
        self.assertLessEqual(weights["A"] + weights["B"], .5000001)

    def test_volatility_target_without_leverage(self):
        weights = constrain_weights([1, 1, 1, 1], self.symbols, **self.constraints)
        adjusted, report = volatility_target(weights, regularize_covariance(self.returns * 5), target=.1, maximum_risky=.95)
        self.assertLessEqual(sum(adjusted[s] for s in self.symbols), sum(weights[s] for s in self.symbols)); self.assertLessEqual(report["scale"], 1)

    def test_low_volatility_does_not_leverage(self):
        weights = constrain_weights([1, 1, 1, 1], self.symbols, **self.constraints)
        adjusted, _ = volatility_target(weights, regularize_covariance(self.returns * .01), target=.2)
        self.assertLessEqual(sum(adjusted[s] for s in self.symbols), sum(weights[s] for s in self.symbols))

    def test_rebalance_schedules(self):
        data, benchmark = sample(); dates, symbols, returns, bench, _ = aligned_return_data(data, benchmark)
        daily, audit_daily = simulate_method("equal_weight", dates, symbols, returns, bench, 80, 100, 0, self.config(rebalance="daily"), 1)
        _, audit_weekly = simulate_method("equal_weight", dates, symbols, returns, bench, 80, 100, 0, self.config(rebalance="weekly"), 1)
        self.assertEqual(len(daily), 20); self.assertGreater(len(audit_daily), len(audit_weekly))

    def test_no_trade_buffer_and_turnover_limit(self):
        data, benchmark = sample(); dates, symbols, returns, bench, _ = aligned_return_data(data, benchmark)
        daily, _ = simulate_method("equal_weight", dates, symbols, returns, bench, 80, 100, 0,
                                   self.config(rebalance="daily", no_trade_buffer=.5, turnover_limit=.1), 1)
        self.assertLessEqual(max(row["turnover"] for row in daily), .1000001)

    def test_transaction_cost_accounting_once(self):
        data, benchmark = sample(); dates, symbols, returns, bench, _ = aligned_return_data(data, benchmark)
        free, _ = simulate_method("equal_weight", dates, symbols, returns, bench, 80, 100, 0, self.config(transaction_cost_bps=0, slippage_bps=0), 1)
        costly, _ = simulate_method("equal_weight", dates, symbols, returns, bench, 80, 100, 0, self.config(transaction_cost_bps=20, slippage_bps=5), 1)
        self.assertLess(performance_summary(costly)["cumulative_return"], performance_summary(free)["cumulative_return"])

    def test_portfolio_accounting_invariants(self):
        data, benchmark = sample(); dates, symbols, returns, bench, _ = aligned_return_data(data, benchmark)
        daily, _ = simulate_method("risk_parity", dates, symbols, returns, bench, 80, 100, 0, self.config(), 1)
        self.assertTrue(all(row["portfolio_equity"] > 0 and abs(row["equity_reconciliation_error"]) < 1e-12 for row in daily))

    def test_risk_contribution_calculations(self):
        weights = allocate("equal_weight", self.returns, self.symbols, **self.constraints)
        result = risk_contributions(weights, regularize_covariance(self.returns))
        self.assertAlmostEqual(sum(result["percentage"]), 1); self.assertGreater(result["diversification_ratio"], 1)

    def test_benchmark_metrics(self):
        rows = [{"net_return": .01, "gross_return": .011, "benchmark_return": .005, "turnover": .1, "transaction_cost": .001, "cash_weight": .1} for _ in range(30)]
        result = performance_summary(rows)
        for name in ("beta", "alpha", "tracking_error", "information_ratio", "upside_capture", "downside_capture", "worst_day"):
            self.assertIn(name, result)

    def test_stress_scenarios(self):
        weights = allocate("equal_weight", self.returns, self.symbols, **self.constraints)
        rows = stress_test(weights, {"A": "tech", "B": "tech", "C": "other", "D": "other"})
        self.assertEqual(len({row["scenario"] for row in rows}), 9); self.assertTrue(any(row["control_response"] == "reduce_risk_to_cash" for row in rows))

    def test_walk_forward_freezing_and_future_mutation(self):
        data, benchmark = sample(); config = self.config()
        first = run_portfolio_research(data, benchmark, config, methods=("equal_weight", "inverse_volatility"))
        changed = {symbol: list(values) for symbol, values in data.items()}
        for symbol, values in changed.items():
            for index in range(125, len(values)):
                old = values[index]; price = old.close * 10; values[index] = Bar(old.timestamp, price, price, price, price, old.volume)
        second = run_portfolio_research(changed, benchmark, config, methods=("equal_weight", "inverse_volatility"))
        self.assertEqual(first.daily[:20], second.daily[:20]); self.assertEqual(first.folds[0], second.folds[0])

    def test_deterministic_results(self):
        data, benchmark = sample(); config = self.config()
        self.assertEqual(run_portfolio_research(data, benchmark, config).folds, run_portfolio_research(data, benchmark, config).folds)

    def test_missing_dates_are_inner_aligned(self):
        data, benchmark = sample(80); data["A"] = data["A"][:20] + data["A"][21:]
        dates, _, returns, _, _ = aligned_return_data(data, benchmark)
        self.assertEqual(len(dates), len(returns)); self.assertLess(len(dates), 79)

    def test_stale_price_protection(self):
        data, benchmark = sample(); start = 70
        values = data["A"]
        stale_price = values[start].close
        for index in range(start, start + 10): values[index] = Bar(values[index].timestamp, stale_price, stale_price, stale_price, stale_price, values[index].volume)
        dates, symbols, returns, bench, _ = aligned_return_data(data, benchmark)
        _, audits = simulate_method("equal_weight", dates, symbols, returns, bench, 75, 95, 0, self.config(rebalance="daily", stale_days=3), 1)
        self.assertTrue(any("stale_price_protection" in row["rebalance_reason"] for row in audits))

    def test_optimization_failure_fallback(self):
        flat = np.zeros((50, 4))
        weights = allocate("minimum_variance", flat, self.symbols, **self.constraints)
        validate_weights(weights)

    def test_csv_schemas_and_contents(self):
        data, benchmark = sample(); result = run_portfolio_research(data, benchmark, self.config(), methods=("equal_weight", "cash"))
        weights = allocate("equal_weight", self.returns, self.symbols, **self.constraints)
        result = replace(result, stress=stress_test(weights))
        with tempfile.TemporaryDirectory() as directory:
            paths = export_portfolio_results(Path(directory) / "portfolio.csv", result)
            expected = {"daily": 15, "allocations": 12, "folds": 14, "stress": 9}
            for name, path in paths.items():
                with path.open(newline="", encoding="utf-8") as handle: rows = list(csv.reader(handle))
                self.assertGreater(len(rows), 1); self.assertEqual(len(rows[0]), expected[name])


if __name__ == "__main__": unittest.main()
