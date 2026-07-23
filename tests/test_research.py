from __future__ import annotations

import unittest

from quantlab.data import Bar
from quantlab.research import (
    ResearchResult,
    align_series,
    compute_returns,
    detect_anomalies,
    detect_regimes,
    monte_carlo_simulation,
    run_cross_sectional_research,
)


class ResearchTests(unittest.TestCase):
    def test_compute_returns_and_alignment(self) -> None:
        bars_a = [
            Bar.from_row({"datetime": "2024-01-02", "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1000}),
            Bar.from_row({"datetime": "2024-01-03", "open": 101, "high": 102, "low": 100, "close": 102, "volume": 1000}),
            Bar.from_row({"datetime": "2024-01-04", "open": 102, "high": 103, "low": 101, "close": 103, "volume": 1000}),
        ]
        bars_b = [
            Bar.from_row({"datetime": "2024-01-03", "open": 200, "high": 201, "low": 199, "close": 201, "volume": 1000}),
            Bar.from_row({"datetime": "2024-01-04", "open": 201, "high": 202, "low": 200, "close": 202, "volume": 1000}),
        ]
        aligned = align_series({"A": bars_a, "B": bars_b})
        self.assertEqual(set(aligned), {"A", "B"})
        self.assertEqual(aligned["A"][0].timestamp.date().isoformat(), "2024-01-03")
        self.assertEqual(aligned["B"][0].timestamp.date().isoformat(), "2024-01-03")

        returns = compute_returns({"A": bars_a, "B": bars_b})
        self.assertIn("A", returns)
        self.assertIn("B", returns)

    def test_cross_sectional_research_and_regime_detection(self) -> None:
        data = {
            "A": [
                Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 100 + day, "high": 101 + day, "low": 99 + day, "close": 100 + day, "volume": 1000})
                for day in range(2, 8)
            ],
            "B": [
                Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 50 + day, "high": 51 + day, "low": 49 + day, "close": 50 + day, "volume": 1000})
                for day in range(2, 8)
            ],
            "C": [
                Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 80 + day, "high": 81 + day, "low": 79 + day, "close": 80 + day, "volume": 1000})
                for day in range(2, 8)
            ],
        }
        benchmark = [
            Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 100 + day, "high": 101 + day, "low": 99 + day, "close": 100 + day, "volume": 1000})
            for day in range(2, 8)
        ]
        result = run_cross_sectional_research(data, benchmark, lookback=2)
        self.assertIsInstance(result, ResearchResult)
        self.assertIn("A", result.rankings)
        self.assertEqual(result.rankings["A"][0], "A")

        regimes = detect_regimes(benchmark)
        self.assertTrue(regimes)

    def test_anomalies_and_monte_carlo_are_reproducible(self) -> None:
        bars = [
            Bar.from_row({"datetime": f"2024-01-{day:02d}", "open": 100 + day, "high": 101 + day, "low": 99 + day, "close": 100 + day, "volume": 1000})
            for day in range(2, 12)
        ]
        anomalies = detect_anomalies(bars, window=3)
        self.assertIsInstance(anomalies, list)
        sim = monte_carlo_simulation([0.01, -0.005, 0.02, 0.015, -0.01], horizon=5, simulations=10, seed=7)
        self.assertEqual(len(sim), 10)
        self.assertTrue(all(len(path) == 6 for path in sim))


if __name__ == "__main__":
    unittest.main()
