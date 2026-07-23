"""Transparent uncertainty estimates for factor research."""
from __future__ import annotations

import math
from statistics import NormalDist
from typing import Sequence

import numpy as np


def mean_inference(values: Sequence[float], confidence: float = .95) -> dict[str, float | int | str]:
    array = np.asarray(values, dtype=float)
    if len(array) == 0 or not np.all(np.isfinite(array)) or not 0 < confidence < 1: raise ValueError("invalid inference inputs")
    estimate = float(array.mean()); standard_error = float(array.std(ddof=1)/math.sqrt(len(array))) if len(array)>1 else 0.0
    critical = NormalDist().inv_cdf((1+confidence)/2); t_stat = estimate/standard_error if standard_error else 0.0
    p_value = 2*(1-NormalDist().cdf(abs(t_stat))) if standard_error else 1.0
    return {"estimate": estimate, "standard_error": standard_error, "t_statistic": t_stat,
            "confidence_interval_low": estimate-critical*standard_error, "confidence_interval_high": estimate+critical*standard_error,
            "raw_p_value": p_value, "observation_count": len(array), "warning": "insufficient sample" if len(array)<20 else ""}


def block_bootstrap(values: Sequence[float], *, block_size: int = 5, samples: int = 200, seed: int = 7,
                    confidence: float = .95) -> tuple[float, float]:
    array = np.asarray(values, dtype=float)
    if len(array)<2 or block_size<=0 or samples<=0: raise ValueError("invalid bootstrap inputs")
    rng=np.random.default_rng(seed); estimates=[]
    for _ in range(samples):
        pieces=[]
        while sum(len(piece) for piece in pieces)<len(array):
            start=int(rng.integers(0,max(1,len(array)-block_size+1))); pieces.append(array[start:start+block_size])
        estimates.append(float(np.concatenate(pieces)[:len(array)].mean()))
    alpha=(1-confidence)/2
    return float(np.quantile(estimates,alpha)),float(np.quantile(estimates,1-alpha))


def permutation_p_value(scores: Sequence[float], outcomes: Sequence[float], *, samples: int = 200, seed: int = 7) -> float:
    left,right=np.asarray(scores),np.asarray(outcomes)
    if len(left)!=len(right) or len(left)<2: raise ValueError("invalid permutation inputs")
    observed=abs(float(np.corrcoef(left,right)[0,1])) if left.std() and right.std() else 0.0; rng=np.random.default_rng(seed)
    null=[abs(float(np.corrcoef(rng.permutation(left),right)[0,1])) if left.std() and right.std() else 0.0 for _ in range(samples)]
    return (1+sum(value>=observed for value in null))/(samples+1)
