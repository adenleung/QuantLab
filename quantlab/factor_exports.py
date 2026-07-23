"""Stable Phase 7 CSV schemas and deterministic export."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Mapping, Sequence

SCHEMAS = {
"scores":["date","symbol","fold","eligibility","exclusion_reason","factor_name","raw_value","clipped_value","standardized_score","neutralized_score","rank","quantile","data_availability_date","source_period","regime","data_quality_flag"],
"daily":["date","fold","factor_name","configuration_id","regime","gross_return","net_return","benchmark_return","transaction_cost","turnover","cash_weight","portfolio_equity","drawdown","eligible_symbol_count","long_quantile_return","bottom_quantile_return","diagnostic_spread_return"],
"holdings":["date","fold","factor_name","configuration_id","symbol","pre_trade_weight","target_weight","constrained_weight","post_trade_weight","simulated_trade","cost","factor_score","factor_rank","quantile","sector","liquidity_measure","rebalance_reason"],
"folds":["fold","factor_name","configuration_id","train_dates","validation_dates","test_dates","selected","selection_metric","validation_score","test_information_coefficient","gross_return","net_return","benchmark_return","turnover","cost","volatility","Sharpe_ratio","maximum_drawdown","regime_coverage","symbol_count"],
"regimes":["fold","date","regime","prior_regime","transition","trend_measure","volatility_measure","correlation_measure","threshold_source","duration","factor_name","factor_return","benchmark_return"],
"statistics":["hypothesis_family","hypothesis_id","factor_name","configuration_id","metric","estimate","standard_error","confidence_interval_low","confidence_interval_high","raw_p_value","Bonferroni_adjusted","Holm_adjusted","BH_adjusted","rejected_raw","rejected_adjusted","observation_count","method","warning"],
"configurations":["configuration_id","factor_definition","parameters","preprocessing","neutralization","universe_rules","cost_assumption","validation_objective","attempted","selected","rejection_reason","creation_order"],
"robustness":["factor_name","base_configuration_id","variant_selected_configurations","robustness_test","experiment_type","changed_parameter","original_value","alternative_value","gross_result","net_result","information_coefficient","turnover","selected_configuration_changed","sign_changed","material_ic_change","material_net_change","parameter_or_data_dependence","conclusion"],
"pca":["fold","component","explained_variance_ratio","symbol_or_factor","loading","interpretable_factor","correlation","stability_measure","train_or_test","warning"]}


def export_factor_results(base_path:str|Path,datasets:Mapping[str,Sequence[Mapping[str,object]]])->dict[str,Path]:
    base=Path(base_path);base.parent.mkdir(parents=True,exist_ok=True);paths={}
    for name,schema in SCHEMAS.items():
        path=base if name=="scores" else base.with_name(base.stem+f"-{name}.csv");paths[name]=path
        rows=sorted(datasets.get(name,[]),key=lambda row:tuple(str(row.get(key,"")) for key in schema))
        with path.open("w",newline="",encoding="utf-8") as handle:
            writer=csv.DictWriter(handle,fieldnames=schema,extrasaction="ignore",restval="NA");writer.writeheader()
            for row in rows:writer.writerow({key:("NA" if row.get(key) is None else row.get(key)) for key in schema})
    return paths
