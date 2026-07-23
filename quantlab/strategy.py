from __future__ import annotations

from abc import ABC, abstractmethod

from .data import Bar
from .models import Side


class Strategy(ABC):
    @abstractmethod
    def signal(self, history: list[Bar], current_quantity: int) -> tuple[Side, int] | None:
        """Return an order after observing the latest completed bar."""


class BuyAndHold(Strategy):
    def __init__(self, quantity: int = 100) -> None:
        self.quantity = quantity

    def signal(self, history: list[Bar], current_quantity: int) -> tuple[Side, int] | None:
        return (Side.BUY, self.quantity) if len(history) == 1 and current_quantity == 0 else None


class MovingAverageCross(Strategy):
    def __init__(self, fast: int = 20, slow: int = 50, quantity: int = 100) -> None:
        if not 1 <= fast < slow or quantity <= 0:
            raise ValueError("require 1 <= fast < slow and positive quantity")
        self.fast, self.slow, self.quantity = fast, slow, quantity

    def signal(self, history: list[Bar], current_quantity: int) -> tuple[Side, int] | None:
        if len(history) < self.slow:
            return None
        closes = [bar.close for bar in history]
        fast_mean = sum(closes[-self.fast:]) / self.fast
        slow_mean = sum(closes[-self.slow:]) / self.slow
        if fast_mean > slow_mean and current_quantity == 0:
            return Side.BUY, self.quantity
        if fast_mean < slow_mean and current_quantity > 0:
            return Side.SELL, current_quantity
        return None

