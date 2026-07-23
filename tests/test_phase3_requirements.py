from __future__ import annotations

import csv
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from quantlab.data import Bar
from quantlab.research import (
    align_series, calculate_returns, compute_pca, cross_sectional_features,
    detect_anomalies, detect_regimes, export_research_results, monte_carlo_report, pca_from_bars,
    risk_metrics, rolling_beta, rolling_correlation, run_cross_sectional_research,
    turnover_and_cost,
)


def bars(prices, volumes=None, start=0):
    volumes = volumes or [1000] * len(prices)
    day = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return [Bar(day + timedelta(days=start + i), p, p, p, p, volumes[i]) for i, p in enumerate(prices)]


class Phase3RequirementTests(unittest.TestCase):
    def test_simple_and_log_returns(self):
        self.assertAlmostEqual(calculate_returns([100, 110], "simple")[0], 0.1)
        self.assertAlmostEqual(calculate_returns([100, 110], "log")[0], np.log(1.1))

    def test_date_alignment(self):
        aligned = align_series({"A": bars([1, 2, 3]), "B": bars([5, 6], start=1)})
        self.assertEqual([x.close for x in aligned["A"]], [2, 3])
        self.assertEqual([x.close for x in aligned["B"]], [5, 6])
        pca = pca_from_bars({"A": bars([1, 2, 3, 4]), "B": bars([5, 6, 7], start=1)}, train_size=2)
        self.assertEqual(pca["dates"], ["2024-01-03", "2024-01-04"])

    def test_cross_sectional_ranking_for_every_date(self):
        data = {"FAST": bars([100, 102, 104, 108, 112]), "SLOW": bars([100, 101, 102, 103, 104])}
        table = cross_sectional_features(data, 2)
        dates = sorted({row["date"] for row in table})
        self.assertEqual(len(table), len(dates) * 2)
        for date in dates:
            current = {row["symbol"]: row for row in table if row["date"] == date}
            self.assertEqual(current["FAST"]["momentum_rank"], 1)

    def test_pca_dimensions_variance_and_loadings(self):
        matrix = [[1, 2, 1], [2, 4, 0], [3, 6, -1], [4, 8, -2]]
        result = compute_pca(matrix, 2, symbols=["A", "B", "C"])
        self.assertEqual(np.asarray(result["components"]).shape, (2, 3))
        self.assertEqual(np.asarray(result["scores"]).shape, (4, 2))
        self.assertLessEqual(sum(result["explained_variance_ratio"]), 1.0000001)
        self.assertEqual(set(result["symbol_loadings"]), {"A", "B", "C"})

    def test_pca_fits_training_only(self):
        training = [[1, 2], [2, 1], [3, 4]]
        first = compute_pca(training + [[1000, -1000]], train_size=3)
        second = compute_pca(training + [[-5000, 9000]], train_size=3)
        self.assertEqual(first["training_mean"], second["training_mean"])
        np.testing.assert_allclose(first["components"], second["components"])

    def test_every_regime_classification(self):
        cases = [
            ([100, 101, 102, 103], 1.0, "bull/low_volatility"),
            ([100, 130, 105, 140], .01, "bull/high_volatility"),
            ([140, 139, 138, 137], 1.0, "bear/low_volatility"),
            ([140, 100, 130, 90], .01, "bear/high_volatility"),
        ]
        for prices, threshold, expected in cases:
            with self.subTest(expected=expected):
                result = detect_regimes(bars(prices), 2, 2, 0.0, threshold)
                self.assertEqual(result[-1]["regime"], expected)

    def test_zscore_return_volume_and_volatility_anomalies(self):
        sample = bars([100, 101, 102, 103, 104, 130], [100, 101, 99, 100, 102, 10000])
        found = detect_anomalies(sample, 3, 2, "zscore")
        self.assertTrue({"return", "volume", "volatility"}.issubset({item["type"] for item in found}))

    def test_mad_anomalies(self):
        sample = bars([100, 101, 102.01, 103.0301, 104.060401, 130], [100, 101, 99, 100, 102, 10000])
        found = detect_anomalies(sample, 4, 2, "mad")
        self.assertTrue(any(item["method"] == "mad" for item in found))

    def test_monte_carlo_reproducibility_and_report(self):
        data = {"A": [.01, -.01, .02], "B": [.005, .0, -.005]}
        first = monte_carlo_report(data, [.6, .4], 10, 30, 7)
        second = monte_carlo_report(data, [.6, .4], 10, 30, 7)
        self.assertEqual(first, second)
        self.assertIn("probability_of_loss", first)
        self.assertEqual(len(first["maximum_drawdowns"]), 30)

    def test_risk_beta_alpha_rolling_and_cost_metrics(self):
        asset, market = [.01, -.02, .03, .01], [.005, -.01, .02, .0]
        result = risk_metrics(asset, benchmark_returns=market)
        for name in ("annualized_return", "annualized_volatility", "sharpe", "sortino", "maximum_drawdown", "calmar", "var", "cvar", "beta", "alpha"):
            self.assertIn(name, result)
        self.assertEqual(len(rolling_beta(asset, market, 3)), 2)
        self.assertEqual(len(rolling_correlation(asset, market, 3)), 2)
        self.assertAlmostEqual(turnover_and_cost([[.5, .5], [.6, .4]], 10)["turnover"], .1)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            compute_pca([[1, 2]], train_size=1)
        with self.assertRaises(ValueError):
            monte_carlo_report({"A": [.01], "B": [.02]}, [.8, .8])
        with self.assertRaises(ValueError):
            calculate_returns([1, 0])

    def test_csv_export(self):
        result = run_cross_sectional_research({"A": bars([10, 11, 12]), "B": bars([10, 10.5, 11])}, bars([10, 11, 12]), 2)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "features.csv"
            export_research_results(path, result)
            with path.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(set(rows[0]), {"date", "symbol", "momentum", "average_return", "volatility", "momentum_rank", "average_return_rank", "volatility_rank"})

    def test_explicit_lookahead_prevention(self):
        original = {"A": bars([100, 101, 102, 103]), "B": bars([100, 100, 100, 100])}
        changed = {"A": bars([100, 101, 102, 10000]), "B": original["B"]}
        before = cross_sectional_features(original, 2)
        after = cross_sectional_features(changed, 2)
        first_date = before[0]["date"]
        self.assertEqual([row for row in before if row["date"] == first_date], [row for row in after if row["date"] == first_date])


if __name__ == "__main__":
    unittest.main()
