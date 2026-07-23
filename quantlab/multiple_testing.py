"""Family-wide p-value corrections; failed hypotheses are retained."""
from __future__ import annotations

from typing import Sequence

import numpy as np


def adjust_p_values(p_values: Sequence[float], alpha: float=.05) -> list[dict[str,float|bool]]:
    values=np.asarray(p_values,dtype=float)
    if len(values)==0 or np.any((values<0)|(values>1)) or not 0<alpha<1: raise ValueError("invalid p-values")
    count=len(values); order=np.argsort(values,kind="mergesort")
    bon=np.minimum(values*count,1)
    holm=np.empty(count); running=0.0
    for position,index in enumerate(order): running=max(running,(count-position)*values[index]); holm[index]=min(running,1)
    bh=np.empty(count); running=1.0
    for position in range(count-1,-1,-1):
        index=order[position]; running=min(running,values[index]*count/(position+1)); bh[index]=running
    return [{"raw_p_value":float(values[i]),"Bonferroni_adjusted":float(bon[i]),"Holm_adjusted":float(holm[i]),
             "BH_adjusted":float(bh[i]),"rejected_raw":bool(values[i]<=alpha),"rejected_adjusted":bool(bh[i]<=alpha)} for i in range(count)]
