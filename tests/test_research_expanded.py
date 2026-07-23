from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from quantlab.data import Bar
from quantlab.research import (
    compute_correlation,
    compute_pca,
    compute_returns,
    detect_anomalies,
    detect_regimes,
    export_research_results,
    monte_carlo_simulation,
    rolling_stats,
    run_cross_sectional_research,
)


class ExpandedResearchTests(unittest.TestCase):
    def test_return_and_correlation_calculations(self) -> None:
        bars_a = [
            Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 100 + day, "high": 101 + day, "low": 99 + day, "close": 100 + day, "volume": 1000})
            for day in range(2, 8)
        ]
        bars_b = [
            Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 200 + day, "high": 201 + day, "low": 199 + day, "close": 200 + day, "volume": 1000})
            for day in range(2, 8)
        ]
        result = compute_returns({"A": bars_a, "B": bars_b})
        self.assertEqual(len(result["A"]), 5)
        self.assertEqual(len(result["B"]), 5)
        corr = compute_correlation({"A": bars_a, "B": bars_b})
        self.assertIn(("A", "B"), corr)
        self.assertTrue(abs(corr[("A", "B")]) <= 1.0)

    def test_pca_and_ranking_are_deterministic(self) -> None:
        matrix = [
            [0.02, -0.01, 0.03],
            [0.01, 0.00, 0.02],
            [-0.01, 0.02, -0.01],
            [0.03, 0.01, 0.04],
        ]
        pca = compute_pca(matrix)
        self.assertEqual(len(pca["components"]), 3)
        self.assertEqual(len(pca["scores"]), 4)
        self.assertEqual(len(pca["explained_variance_ratio"]), 1)

        bars = {
            "A": [Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 100 + day, "high": 101 + day, "low": 99 + day, "close": 100 + day, "volume": 1000}) for day in range(2, 8)],
            "B": [Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 90 + day, "high": 91 + day, "low": 89 + day, "close": 90 + day, "volume": 1000}) for day in range(2, 8)],
            "C": [Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 110 + day, "high": 111 + day, "low": 109 + day, "close": 110 + day, "volume": 1000}) for day in range(2, 8)],
        }
        result = run_cross_sectional_research(bars, bars["A"], lookback=2)
        self.assertEqual(result.rankings["A"][0], "A")

    def test_regimes_and_anomalies(self) -> None:
        bars = [
            Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 100 + day, "high": 101 + day, "low": 99 + day, "close": 100 + day, "volume": 1000})
            for day in range(2, 16)
        ]
        regimes = detect_regimes(bars)
        self.assertTrue(regimes)
        anomalies = detect_anomalies(bars, window=3)
        self.assertIsInstance(anomalies, list)

    def test_monte_carlo_and_csv_export(self) -> None:
        paths = monte_carlo_simulation([0.01, -0.005, 0.02, 0.015, -0.01], horizon=4, simulations=10, seed=11)
        self.assertEqual(len(paths), 10)
        self.assertTrue(all(len(path) == 5 for path in paths))

        with tempfile.TemporaryDirectory() as tmpdir:
            export_path = Path(tmpdir) / "research.csv"
            export_research_results(export_path, run_cross_sectional_research({
                "A": [Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 100 + day, "high": 101 + day, "low": 99 + day, "close": 100 + day, "volume": 1000}) for day in range(2, 8)],
                "B": [Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 90 + day, "high": 91 + day, "low": 89 + day, "close": 90 + day, "volume": 1000}) for day in range(2, 8)],
            }, [Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 100 + day, "high": 101 + day, "low": 99 + day, "close": 100 + day, "volume": 1000}) for day in range(2, 8)]))
            with export_path.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.reader(handle))
            self.assertGreater(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
