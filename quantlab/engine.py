from __future__ import annotations

from dataclasses import dataclass

from .broker import Broker
from .data import Bar, _validate_order
from .metrics import calculate_metrics
from .models import Order
from .strategy import Strategy


@dataclass(frozen=True, slots=True)
class BacktestResult:
    equity: list[float]
    metrics: dict[str, float]
    trade_count: int
    rejected_order_count: int
    final_cash: float
    final_quantity: int


class BacktestEngine:
    def __init__(self, bars: list[Bar], strategy: Strategy, broker: Broker | None = None) -> None:
        _validate_order(bars)
        self.bars = bars
        self.strategy = strategy
        self.broker = broker or Broker()

    def run(self) -> BacktestResult:
        history: list[Bar] = []
        equity: list[float] = []
        pending: Order | None = None
        for bar in self.bars:
            if pending is not None:
                self.broker.execute(pending, bar.open, bar.timestamp)
                pending = None
            history.append(bar)
            equity.append(self.broker.equity(bar.close))
            signal = self.strategy.signal(history, self.broker.quantity)
            if signal is not None:
                side, quantity = signal
                pending = Order(side, quantity, bar.timestamp)
        return BacktestResult(
            equity=equity,
            metrics=calculate_metrics(equity),
            trade_count=len(self.broker.fills),
            rejected_order_count=len(self.broker.rejections),
            final_cash=self.broker.cash,
            final_quantity=self.broker.quantity,
        )

