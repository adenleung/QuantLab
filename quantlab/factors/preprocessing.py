"""Per-date cross-sectional preprocessing and neutralization."""
from __future__ import annotations

from typing import Mapping, Sequence

import numpy as np


def preprocess_cross_section(values: Mapping[str, float | None], *, winsorization: float = .05,
                             method: str = "zscore", groups: Mapping[str, str] | None = None,
                             exposures: Mapping[str, Sequence[float]] | None = None) -> list[dict[str, float | str]]:
    if not 0 <= winsorization < .5 or method not in {"zscore", "robust", "rank"}: raise ValueError("invalid preprocessing")
    valid = [(symbol, float(value)) for symbol, value in sorted(values.items()) if value is not None and np.isfinite(value)]
    if not valid: return []
    symbols, raw = [item[0] for item in valid], np.asarray([item[1] for item in valid])
    low, high = np.quantile(raw, [winsorization, 1-winsorization]); clipped = np.clip(raw, low, high)
    if method == "rank":
        order = np.argsort(clipped, kind="mergesort"); standardized = np.empty(len(raw)); standardized[order] = np.linspace(-1, 1, len(raw))
    elif method == "robust":
        median = np.median(clipped); mad = np.median(np.abs(clipped-median)); standardized = np.zeros(len(raw)) if mad == 0 else .67448975*(clipped-median)/mad
    else:
        scale = clipped.std(ddof=0); standardized = np.zeros(len(raw)) if scale == 0 else (clipped-clipped.mean())/scale
    neutralized = standardized.copy()
    if groups:
        for group in sorted(set(groups.get(symbol, "unknown") for symbol in symbols)):
            indices = [index for index, symbol in enumerate(symbols) if groups.get(symbol, "unknown") == group]
            if len(indices) >= 2: neutralized[indices] -= neutralized[indices].mean()
    if exposures:
        design = np.asarray([[1.0] + list(exposures[symbol]) for symbol in symbols])
        neutralized -= design @ np.linalg.pinv(design) @ neutralized
    order = np.argsort(neutralized, kind="mergesort"); ranks = np.empty(len(raw), dtype=int); ranks[order] = np.arange(1, len(raw)+1)
    return [{"symbol": symbol, "raw_value": float(raw[index]), "clipped_value": float(clipped[index]),
             "standardized_score": float(standardized[index]), "neutralized_score": float(neutralized[index]), "rank": int(ranks[index])}
            for index, symbol in enumerate(symbols)]
