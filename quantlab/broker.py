from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .models import Fill, Order, Side


@dataclass(frozen=True, slots=True)
class BrokerConfig:
    initial_cash: float = 100_000.0
    commission_fixed: float = 1.0
    commission_rate: float = 0.0005
    slippage_bps: float = 2.0
    max_position_fraction: float = 0.25

    def __post_init__(self) -> None:
        if self.initial_cash <= 0 or not 0 < self.max_position_fraction <= 1:
            raise ValueError("invalid broker configuration")
        if min(self.commission_fixed, self.commission_rate, self.slippage_bps) < 0:
            raise ValueError("trading costs cannot be negative")


class Broker:
    def __init__(self, config: BrokerConfig | None = None) -> None:
        self.config = config or BrokerConfig()
        self.cash = self.config.initial_cash
        self.quantity = 0
        self.average_cost = 0.0
        self.realized_pnl = 0.0
        self.fills: list[Fill] = []
        self.rejections: list[str] = []

    def equity(self, market_price: float) -> float:
        return self.cash + self.quantity * market_price

    def execute(self, order: Order, open_price: float, timestamp: datetime) -> Fill | None:
        direction = 1 if order.side is Side.BUY else -1
        price = open_price * (1 + direction * self.config.slippage_bps / 10_000)
        notional = price * order.quantity
        commission = self.config.commission_fixed + notional * self.config.commission_rate

        if order.side is Side.BUY:
            projected_position = (self.quantity + order.quantity) * price
            projected_equity = self.equity(price) - commission
            if notional + commission > self.cash:
                return self._reject("insufficient cash")
            if projected_position > projected_equity * self.config.max_position_fraction + 1e-9:
                return self._reject("position limit exceeded")
            total_cost = self.average_cost * self.quantity + notional + commission
            self.quantity += order.quantity
            self.average_cost = total_cost / self.quantity
            self.cash -= notional + commission
        else:
            if order.quantity > self.quantity:
                return self._reject("short selling is disabled")
            self.cash += notional - commission
            self.realized_pnl += (price - self.average_cost) * order.quantity - commission
            self.quantity -= order.quantity
            if self.quantity == 0:
                self.average_cost = 0.0

        fill = Fill(order.side, order.quantity, price, commission, timestamp)
        self.fills.append(fill)
        return fill

    def _reject(self, reason: str) -> None:
        self.rejections.append(reason)
        return None

