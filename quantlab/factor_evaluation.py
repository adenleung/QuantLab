"""Cross-sectional factor-return estimation; coefficients are non-causal associations."""
from __future__ import annotations

from typing import Any,Sequence

import numpy as np


def date_level_factor_regression(rows:Sequence[dict[str,Any]],factor_names:Sequence[str],ridge:float=1e-6)->list[dict[str,Any]]:
    if not factor_names or ridge<0:raise ValueError("invalid factor regression inputs")
    output=[]
    for date_value in sorted({row["date"] for row in rows}):
        daily=[row for row in rows if row["date"]==date_value and row.get("factor_name") in factor_names and row.get("neutralized_score") is not None]
        by_symbol={symbol:{} for symbol in sorted({row["symbol"] for row in daily})};outcomes={}
        for row in daily:by_symbol[row["symbol"]][row["factor_name"]]=float(row["neutralized_score"]);outcomes[row["symbol"]]=float(row["forward_return"])
        complete=[symbol for symbol in by_symbol if all(name in by_symbol[symbol] for name in factor_names)]
        if len(complete)<=len(factor_names):
            output.append({"date":date_value,"observation_count":len(complete),"condition_number":float("inf"),"coefficients":{},"warning":"insufficient cross-section"});continue
        x=np.asarray([[by_symbol[symbol][name] for name in factor_names] for symbol in complete]);y=np.asarray([outcomes[symbol] for symbol in complete]);design=np.column_stack((np.ones(len(x)),x))
        condition=float(np.linalg.cond(design));penalty=np.eye(design.shape[1])*ridge;penalty[0,0]=0
        coefficients=np.linalg.pinv(design.T@design+penalty)@design.T@y
        output.append({"date":date_value,"observation_count":len(complete),"condition_number":condition,
                       "coefficients":{name:float(coefficients[index+1]) for index,name in enumerate(factor_names)},
                       "warning":"unstable multicollinearity" if condition>1e6 else ""})
    return output
