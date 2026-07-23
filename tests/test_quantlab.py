from datetime import datetime, timedelta, timezone
import unittest

from quantlab.broker import Broker, BrokerConfig
from quantlab.data import Bar, synthetic_bars
from quantlab.engine import BacktestEngine
from quantlab.models import Order, Side
from quantlab.strategy import BuyAndHold, MovingAverageCross


class QuantLabTests(unittest.TestCase):
    def test_synthetic_data_is_reproducible_and_valid(self):
        self.assertEqual(synthetic_bars(10, 4), synthetic_bars(10, 4))
        self.assertEqual(len(synthetic_bars(10)), 10)

    def test_buy_fill_applies_slippage_and_commission(self):
        config = BrokerConfig(initial_cash=10_000, commission_fixed=1, commission_rate=0, slippage_bps=10, max_position_fraction=1)
        broker = Broker(config)
        now = datetime.now(timezone.utc)
        fill = broker.execute(Order(Side.BUY, 10, now), 100, now)
        self.assertAlmostEqual(fill.price, 100.1)
        self.assertAlmostEqual(broker.cash, 8998.0)

    def test_risk_controls_reject_oversized_order(self):
        broker = Broker(BrokerConfig(initial_cash=10_000, max_position_fraction=0.25))
        now = datetime.now(timezone.utc)
        self.assertIsNone(broker.execute(Order(Side.BUY, 30, now), 100, now))
        self.assertEqual(broker.quantity, 0)

    def test_signal_fills_on_next_bar_open(self):
        start = datetime(2024, 1, 1, tzinfo=timezone.utc)
        bars = [Bar(start + timedelta(days=i), p, p, p, p, 1000) for i, p in enumerate((100, 120, 80))]
        broker = Broker(BrokerConfig(initial_cash=100_000, commission_fixed=0, commission_rate=0, slippage_bps=0, max_position_fraction=1))
        BacktestEngine(bars, BuyAndHold(10), broker).run()
        self.assertEqual(broker.fills[0].price, 120)

    def test_moving_average_backtest_runs(self):
        result = BacktestEngine(synthetic_bars(200), MovingAverageCross(5, 20, 10)).run()
        self.assertEqual(len(result.equity), 200)
        self.assertIn("max_drawdown", result.metrics)


if __name__ == "__main__":
    unittest.main()
