"""Point-in-time fundamental alignment and factor-universe construction."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Mapping, Sequence

import numpy as np

from .data import Bar


@dataclass(frozen=True, slots=True)
class FundamentalObservation:
    symbol: str
    fiscal_period_end: date
    values: Mapping[str, float]
    publication_date: date | None = None
    availability_date: date | None = None
    data_quality_flag: str = "ok"

    def usable_date(self, reporting_delay_days: int = 90) -> date:
        if reporting_delay_days < 0: raise ValueError("reporting delay cannot be negative")
        usable = self.availability_date or self.publication_date or (self.fiscal_period_end + timedelta(days=reporting_delay_days))
        if self.publication_date and self.publication_date < self.fiscal_period_end:
            raise ValueError("publication date cannot precede fiscal period end")
        if usable < self.fiscal_period_end: raise ValueError("availability date cannot precede fiscal period end")
        if any(not np.isfinite(value) for value in self.values.values()): raise ValueError("fundamentals must be finite")
        return usable


def fundamental_asof(observations: Sequence[FundamentalObservation], symbol: str, decision_date: date,
                     reporting_delay_days: int = 90) -> FundamentalObservation | None:
    eligible = [item for item in observations if item.symbol == symbol and item.usable_date(reporting_delay_days) <= decision_date]
    return max(eligible, key=lambda item: (item.usable_date(reporting_delay_days), item.fiscal_period_end)) if eligible else None


@dataclass(frozen=True, slots=True)
class UniverseRules:
    minimum_price: float = 1.0
    minimum_history: int = 20
    minimum_average_volume: float = 1.0
    maximum_stale_fraction: float = .25
    required_factors: tuple[str, ...] = ()
    included_sectors: tuple[str, ...] = ()
    excluded_sectors: tuple[str, ...] = ()


def point_in_time_universe(data: Mapping[str, list[Bar]], decision_date: date, rules: UniverseRules,
                           *, factor_values: Mapping[str, Mapping[str, float | None]] | None = None,
                           sectors: Mapping[str, str] | None = None,
                           membership: Mapping[date, set[str]] | None = None) -> list[dict[str, Any]]:
    output = []
    for symbol in sorted(data):
        history = [bar for bar in data[symbol] if bar.timestamp.date() < decision_date]
        reasons = []
        if len(history) < rules.minimum_history: reasons.append("insufficient_history")
        if history and history[-1].close < rules.minimum_price: reasons.append("price_below_minimum")
        if history and np.mean([bar.volume for bar in history[-rules.minimum_history:]]) < rules.minimum_average_volume: reasons.append("volume_below_minimum")
        if len(history) >= 2:
            stale = np.mean([left.close == right.close for left, right in zip(history[-rules.minimum_history:-1], history[-rules.minimum_history+1:])])
            if stale > rules.maximum_stale_fraction: reasons.append("stale_price")
        sector = (sectors or {}).get(symbol, "unknown")
        if rules.included_sectors and sector not in rules.included_sectors: reasons.append("sector_not_included")
        if sector in rules.excluded_sectors: reasons.append("sector_excluded")
        if membership is not None:
            eligible_dates = [date_value for date_value in membership if date_value <= decision_date]
            if not eligible_dates or symbol not in membership[max(eligible_dates)]: reasons.append("not_benchmark_member")
        for factor in rules.required_factors:
            value = (factor_values or {}).get(symbol, {}).get(factor)
            if value is None or not np.isfinite(value): reasons.append(f"missing_{factor}")
        output.append({"date": decision_date.isoformat(), "symbol": symbol, "eligible": not reasons,
                       "exclusion_reason": "|".join(reasons), "history_count": len(history), "sector": sector})
    return output
