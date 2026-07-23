from __future__ import annotations

import csv
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from quantlab.data import Bar, synthetic_bars
from quantlab.ml_research import (
    FrozenPipeline, MLConfig, build_ml_dataset, chronological_folds, classification_metrics,
    export_ml_results, feature_matrix, permutation_sanity_check, regression_metrics,
    run_ml_research,
)


def rising_bars(count=80, daily=.01):
    start = datetime(2024, 1, 1, tzinfo=timezone.utc); price = 100.0; output = []
    for index in range(count):
        output.append(Bar(start + timedelta(days=index), price, price, price, price, 1000 + index))
        price *= 1 + daily
    return output


def sample_data(count=180):
    return ({"A": synthetic_bars(count, 1), "B": synthetic_bars(count, 2), "C": synthetic_bars(count, 3)}, synthetic_bars(count, 20))


class MLResearchTests(unittest.TestCase):
    def config(self, **changes):
        values = dict(task="regression", train_size=60, validation_size=20, test_size=20, step_size=20, seed=4)
        values.update(changes); return MLConfig(**values)

    def test_target_alignment_and_horizon(self):
        data = {"A": rising_bars()}; rows, _ = build_ml_dataset(data, rising_bars(), horizon=3)
        self.assertAlmostEqual(rows[0]["forward_return"], 1.01 ** 3 - 1)
        self.assertGreater(rows[0]["target_end_date"], rows[0]["date"])

    def test_features_are_shifted_one_bar(self):
        original = rising_bars(); changed = list(original)
        item = changed[30]; changed[30] = Bar(item.timestamp, 1000, 1000, 1000, 1000, item.volume)
        before, names = build_ml_dataset({"A": original}, original)
        after, _ = build_ml_dataset({"A": changed}, original)
        date = original[30].timestamp.date().isoformat()
        left, right = next(row for row in before if row["date"] == date), next(row for row in after if row["date"] == date)
        self.assertEqual([left[name] for name in names], [right[name] for name in names])

    def test_target_columns_rejected_from_features(self):
        with self.assertRaises(ValueError): feature_matrix([{"forward_return": 1}], ["forward_return"])

    def test_preprocessing_is_training_only(self):
        config = self.config(max_features=2)
        first = FrozenPipeline("ridge", {"alpha": 1}, config, 3).fit(np.array([[1., 2, np.nan], [2, 4, 3], [3, 6, 4]]), np.array([1., 2, 3]))
        mean = first.scaler_mean_.copy(); first.predict(np.array([[10000., -9000, np.inf]]))
        np.testing.assert_allclose(first.scaler_mean_, mean)

    def test_training_only_pca(self):
        config = self.config(use_pca=True, pca_components=2)
        pipeline = FrozenPipeline("ridge", {"alpha": 1}, config, 3).fit(np.arange(30.).reshape(10, 3), np.arange(10.))
        components = pipeline.pca_components_.copy(); pipeline.predict(np.array([[9999., -9999, 5000]]))
        np.testing.assert_allclose(pipeline.pca_components_, components)

    def test_chronological_folds_purge_and_embargo(self):
        data, benchmark = sample_data(); rows, _ = build_ml_dataset(data, benchmark, horizon=3)
        folds = chronological_folds(rows, self.config(horizon=3, embargo=2))
        for fold in folds:
            self.assertLess(fold["train"][-1]["target_end_date"], fold["validation"][0]["date"])
            self.assertLess(fold["validation"][-1]["target_end_date"], fold["test"][0]["date"])

    def test_deterministic_model_selection_and_frozen_test(self):
        data, benchmark = sample_data()
        first = run_ml_research(data, benchmark, self.config()); second = run_ml_research(data, benchmark, self.config())
        self.assertEqual(first.model_audit, second.model_audit); self.assertEqual(first.predictions, second.predictions)

    def test_future_price_mutation_does_not_change_prior_fold(self):
        data, benchmark = sample_data(); first = run_ml_research(data, benchmark, self.config())
        changed = {name: list(values) for name, values in data.items()}
        for name in changed:
            for index in range(130, len(changed[name])):
                old = changed[name][index]; price = old.close * 10
                changed[name][index] = Bar(old.timestamp, price, price, price, price, old.volume)
        second = run_ml_research(changed, benchmark, self.config())
        self.assertEqual(first.predictions[:60], second.predictions[:60])

    def test_shuffled_target_sanity_is_deterministic(self):
        data, benchmark = sample_data()
        self.assertEqual(permutation_sanity_check(data, benchmark, self.config()), permutation_sanity_check(data, benchmark, self.config()))

    def test_no_signal_synthetic_data_runs_without_claim(self):
        rng = np.random.default_rng(2); prices = 100 * np.cumprod(1 + rng.normal(0, .01, 180))
        start = datetime(2024, 1, 1, tzinfo=timezone.utc)
        noise = [Bar(start + timedelta(days=i), p, p, p, p, 1000) for i, p in enumerate(prices)]
        result = run_ml_research({"NOISE": noise}, noise, self.config())
        self.assertIn("multiple testing", result.warnings[0])

    def test_metric_edge_cases(self):
        self.assertEqual(regression_metrics([1, 1], [1, 1])["pearson_ic"], 0)
        result = classification_metrics([1, 1], [1, 1], [.8, .9])
        self.assertTrue(np.isnan(result["roc_auc"]))

    def test_classification_and_ranking_tasks(self):
        data, benchmark = sample_data()
        classification = run_ml_research(data, benchmark, self.config(task="classification"))
        ranking = run_ml_research(data, benchmark, self.config(task="ranking"))
        self.assertIn("accuracy", classification.fold_summaries[0]); self.assertIn("daily_spearman", ranking.fold_summaries[0])

    def test_transaction_costs_and_diagnostics(self):
        data, benchmark = sample_data()
        free = run_ml_research(data, benchmark, self.config(transaction_cost_bps=0))
        costly = run_ml_research(data, benchmark, self.config(transaction_cost_bps=25))
        self.assertLessEqual(costly.aggregate_metrics["net_return"], free.aggregate_metrics["net_return"])
        self.assertIn("cost_sensitivity", costly.diagnostics)
        self.assertIn("phase4_momentum_return", costly.aggregate_metrics)

    def test_csv_schemas(self):
        data, benchmark = sample_data(); result = run_ml_research(data, benchmark, self.config())
        with tempfile.TemporaryDirectory() as directory:
            paths = export_ml_results(Path(directory) / "predictions.csv", result)
            expected = {"predictions": 14, "folds": len(result.fold_summaries[0]), "audit": 5}
            for name, path in paths.items():
                with path.open(newline="", encoding="utf-8") as handle: reader = csv.reader(handle); rows = list(reader)
                self.assertGreater(len(rows), 1); self.assertEqual(len(rows[0]), expected[name])

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError): MLConfig(task="neural_network")
        with self.assertRaises(ValueError): build_ml_dataset({}, rising_bars())
        with self.assertRaises(ValueError): chronological_folds([], self.config())


if __name__ == "__main__": unittest.main()
