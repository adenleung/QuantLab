from __future__ import annotations

import csv
import math
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class Bar:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self) -> None:
        values = (self.open, self.high, self.low, self.close, self.volume)
        if any(not math.isfinite(value) for value in values):
            raise ValueError("bar contains a non-finite value")
        if min(self.open, self.high, self.low, self.close) <= 0:
            raise ValueError("prices must be positive")
        if self.volume < 0:
            raise ValueError("volume cannot be negative")
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close):
            raise ValueError("OHLC values are inconsistent")

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "Bar":
        timestamp_text = row.get("timestamp") or row.get("datetime")
        if timestamp_text is None:
            raise ValueError("timestamp is required")
        if isinstance(timestamp_text, datetime):
            timestamp = timestamp_text
        else:
            parsed = datetime.fromisoformat(str(timestamp_text).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            timestamp = parsed
        values = {
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": float(row["volume"]),
        }
        return cls(timestamp=timestamp, **values)

    def to_row(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
        }


def load_csv(path: str | Path) -> list[Bar]:
    bars: list[Bar] = []
    with Path(path).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            bars.append(Bar.from_row(row))
    validate_bars(bars)
    return bars


def synthetic_bars(days: int = 500, seed: int = 7, start_price: float = 100.0) -> list[Bar]:
    if days < 2 or start_price <= 0:
        raise ValueError("days must be >= 2 and start_price must be positive")
    rng = random.Random(seed)
    bars: list[Bar] = []
    price = start_price
    timestamp = datetime(2020, 1, 1, tzinfo=timezone.utc)
    for i in range(days):
        regime = 0.0005 if (i // 100) % 2 == 0 else -0.00015
        overnight = rng.gauss(0, 0.004)
        intraday = regime + rng.gauss(0, 0.012)
        open_price = max(0.01, price * math.exp(overnight))
        close = max(0.01, open_price * math.exp(intraday))
        spread = abs(rng.gauss(0.006, 0.003))
        high = max(open_price, close) * (1 + spread)
        low = min(open_price, close) * max(0.01, 1 - spread)
        volume = max(0.0, rng.gauss(1_000_000, 180_000))
        bars.append(Bar(timestamp, open_price, high, low, close, volume))
        price = close
        timestamp += timedelta(days=1)
    return bars


def validate_bars(bars: list[Bar]) -> None:
    if len(bars) < 2:
        raise ValueError("at least two bars are required")
    if any(left.timestamp >= right.timestamp for left, right in zip(bars, bars[1:])):
        raise ValueError("timestamps must be strictly increasing")
    if any(not (bar.open and bar.high and bar.low and bar.close) for bar in bars):
        raise ValueError("missing OHLCV values")
    if any(bar.high < max(bar.open, bar.close) or bar.low > min(bar.open, bar.close) for bar in bars):
        raise ValueError("OHLC values are inconsistent")
    if any(bar.open <= 0 or bar.high <= 0 or bar.low <= 0 or bar.close <= 0 or bar.volume < 0 for bar in bars):
        raise ValueError("invalid or negative prices")
    if any(bar.high < bar.low for bar in bars):
        raise ValueError("high must be at least low")
    if len({bar.timestamp.date() for bar in bars}) != len(bars):
        raise ValueError("duplicate dates detected")


def _validate_order(bars: list[Bar]) -> None:
    validate_bars(bars)

