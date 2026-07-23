"""Training-frozen rule regimes, transitions, and correlation diagnostics."""
from __future__ import annotations

from collections import Counter
from typing import Sequence

import numpy as np


def fit_regime_thresholds(benchmark_returns: Sequence[float], *, trend_lookback:int=20, volatility_lookback:int=20) -> dict[str,float|int]:
    values=np.asarray(benchmark_returns,dtype=float)
    if len(values)<max(trend_lookback,volatility_lookback): raise ValueError("insufficient regime training history")
    rolling_vol=[values[i-volatility_lookback:i].std(ddof=1) for i in range(volatility_lookback,len(values)+1)]
    return {"trend_threshold":0.0,"volatility_threshold":float(np.median(rolling_vol)),"trend_lookback":trend_lookback,"volatility_lookback":volatility_lookback}


def classify_regime(history: Sequence[float], thresholds: dict[str,float|int], correlation:float=0.0) -> tuple[str,dict[str,float]]:
    values=np.asarray(history,dtype=float); trend_window=int(thresholds["trend_lookback"]); vol_window=int(thresholds["volatility_lookback"])
    if len(values)<max(trend_window,vol_window): return "unknown",{"trend":float("nan"),"volatility":float("nan"),"correlation":correlation}
    trend=float(values[-trend_window:].mean()); volatility=float(values[-vol_window:].std(ddof=1))
    label=("bull" if trend>=float(thresholds["trend_threshold"]) else "bear") + ("/high_volatility" if volatility>=float(thresholds["volatility_threshold"]) else "/low_volatility")
    if correlation>.9: label="correlation_shock"
    return label,{"trend":trend,"volatility":volatility,"correlation":correlation}


def transition_analysis(labels: Sequence[str], minimum_count:int=3) -> dict[str,object]:
    counts=Counter(zip(labels,labels[1:])); totals=Counter(labels[:-1]); matrix={}
    for (left,right),count in sorted(counts.items()): matrix[f"{left}->{right}"]={"count":count,"probability":count/totals[left],"reliable":count>=minimum_count}
    durations=[]
    if labels:
        current=labels[0]; length=1
        for label in labels[1:]:
            if label==current:length+=1
            else:durations.append((current,length));current=label;length=1
        durations.append((current,length))
    return {"transitions":matrix,"durations":durations,"frequency":dict(Counter(labels))}


def dynamic_correlation(return_matrix: Sequence[Sequence[float]], window:int=20) -> list[dict[str,float]]:
    matrix=np.asarray(return_matrix,dtype=float)
    if matrix.ndim!=2 or window<2: raise ValueError("invalid correlation input")
    output=[]
    for end in range(window,len(matrix)+1):
        correlation=np.corrcoef(matrix[end-window:end],rowvar=False); off=correlation[np.triu_indices(correlation.shape[0],1)]
        eigen=np.linalg.eigvalsh(correlation)
        output.append({"average_correlation":float(np.nanmean(off)),"correlation_concentration":float(np.nanmax(off)),
                       "eigenvalue_concentration":float(eigen[-1]/max(eigen.sum(),1e-12))})
    return output
