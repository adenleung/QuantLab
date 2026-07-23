from __future__ import annotations

import csv
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from quantlab.data import Bar, synthetic_bars
from quantlab.laboratory import (
    StrategyCandidate, evaluate_candidate, export_laboratory_results,
    strategy_signal, walk_forward_test,
)


def bars(prices):
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return [Bar(start + timedelta(days=i), price, price, price, price, 1000) for i, price in enumerate(prices)]


class StrategyLaboratoryTests(unittest.TestCase):
    def test_signal_uses_completed_history(self):
        candidate = StrategyCandidate("momentum", {"lookback": 3, "threshold": 0.0})
        self.assertEqual(strategy_signal([100, 101, 102], candidate), 1)
        self.assertEqual(strategy_signal([100, 99, 98], candidate), 0)

    def test_costs_reduce_out_of_sample_results(self):
        sample = synthetic_bars(180, seed=8)
        candidate = [StrategyCandidate("momentum", {"lookback": 5, "threshold": 0.0})]
        free = walk_forward_test(sample, candidate, train_size=90, test_size=30, transaction_cost_bps=0)
        costly = walk_forward_test(sample, candidate, train_size=90, test_size=30, transaction_cost_bps=25)
        self.assertLessEqual(costly.metrics["out_of_sample_return"], free.metrics["out_of_sample_return"])
        self.assertGreater(costly.metrics["total_transaction_cost"], 0)

    def test_walk_forward_boundaries_are_chronological(self):
        result = walk_forward_test(synthetic_bars(160), train_size=80, test_size=20)
        self.assertEqual(len(result.folds), 4)
        for fold in result.folds:
            self.assertLess(fold.train_end, fold.test_start)

    def test_future_prices_do_not_change_prior_fold(self):
        original = synthetic_bars(120, seed=4)
        changed = list(original)
        for index in range(80, 120):
            old = changed[index]
            price = old.close * 5
            changed[index] = Bar(old.timestamp, price, price, price, price, old.volume)
        candidates = [StrategyCandidate("momentum", {"lookback": 5, "threshold": 0.0}),
                      StrategyCandidate("mean_reversion", {"lookback": 5, "z_threshold": -1.0})]
        first = walk_forward_test(original, candidates, train_size=60, test_size=20)
        second = walk_forward_test(changed, candidates, train_size=60, test_size=20)
        self.assertEqual(first.folds[0].candidate, second.folds[0].candidate)
        self.assertEqual(first.folds[0].training_score, second.folds[0].training_score)
        self.assertEqual(first.daily_results[:20], second.daily_results[:20])

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            walk_forward_test(synthetic_bars(20), train_size=15, test_size=10)
        with self.assertRaises(ValueError):
            evaluate_candidate(synthetic_bars(20), StrategyCandidate("unknown", {}), 1, 10)

    def test_csv_export_contains_out_of_sample_rows(self):
        result = walk_forward_test(synthetic_bars(100), train_size=60, test_size=20)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "walk-forward.csv"
            export_laboratory_results(path, result)
            with path.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 40)
            self.assertEqual(set(rows[0]), {"date", "fold", "strategy", "parameters", "position", "gross_return", "cost", "net_return", "benchmark_return"})


if __name__ == "__main__":
    unittest.main()
