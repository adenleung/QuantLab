"""Leakage-safe chronological factor and regime research orchestration."""
from __future__ import annotations

import hashlib,json,math
from dataclasses import asdict,dataclass,field,replace
from datetime import date,timedelta
from pathlib import Path
from typing import Any,Mapping,Sequence

import numpy as np

from .data import Bar,synthetic_bars
from .factor_data import FundamentalObservation,UniverseRules,fundamental_asof,point_in_time_universe
from .factors import FACTOR_NAMES,calculate_factor,preprocess_cross_section
from .factor_evaluation import date_level_factor_regression
from .inference import block_bootstrap,mean_inference,permutation_p_value
from .multiple_testing import adjust_p_values
from .regimes import classify_regime,dynamic_correlation,fit_regime_thresholds,transition_analysis
from .research import compute_pca,risk_metrics


@dataclass(frozen=True,slots=True)
class FactorConfig:
    train_size:int=80;validation_size:int=30;test_size:int=30;step_size:int=30;purge:int=1;embargo:int=1
    lookbacks:tuple[int,...]=(10,20);skip:int=1;holding_period:int=1;rebalance_interval:int=1;quantiles:int=3;minimum_quantile_size:int=1
    winsorization:float=.05;preprocessing:str="zscore";sector_neutral:bool=False;maximum_weight:float=.4
    transaction_cost_bps:float=10.;slippage_bps:float=2.;no_trade_buffer:float=.01;maximum_turnover:float=.5
    significance_level:float=.05;bootstrap_seed:int=7;bootstrap_samples:int=100;seed:int=7;expanding:bool=True
    selection_metric:str="mean_information_coefficient"
    factor_names:tuple[str,...]=FACTOR_NAMES
    maximum_sector_weight:float=.6
    fundamental_delay_days:int=90
    shuffle_targets:bool=False
    def __post_init__(self)->None:
        if min(self.train_size,self.validation_size,self.test_size,self.step_size,self.holding_period,self.rebalance_interval,self.quantiles)<=0:raise ValueError("invalid factor windows")
        if self.step_size<self.test_size or self.purge<0 or self.embargo<0 or not 0<=self.winsorization<.5:raise ValueError("invalid fold or preprocessing configuration")
        if not self.factor_names or any(name not in FACTOR_NAMES for name in self.factor_names):raise ValueError("invalid factor selection")
        if self.selection_metric not in {"mean_information_coefficient","information_coefficient_stability","top_quantile_excess_return","risk_adjusted_return","turnover_adjusted_return","drawdown","conservative_composite"}:raise ValueError("invalid validation objective")
        if not 0<self.maximum_sector_weight<=1 or self.fundamental_delay_days<0:raise ValueError("invalid sector limit or fundamental delay")


@dataclass(frozen=True,slots=True)
class FactorResearchResult:
    datasets:dict[str,list[dict[str,Any]]];baselines:dict[str,float];diagnostics:dict[str,Any];warnings:list[str];limitations:list[str];conclusion:str


def _correlation(left:Sequence[float],right:Sequence[float],ranked:bool=False)->float:
    a,b=np.asarray(left),np.asarray(right)
    if len(a)<2 or a.std()==0 or b.std()==0:return 0.
    if ranked:
        oa=np.argsort(a,kind="mergesort");ra=np.empty(len(a));ra[oa]=np.arange(len(a));ob=np.argsort(b,kind="mergesort");rb=np.empty(len(b));rb[ob]=np.arange(len(b));a,b=ra,rb
    return float(np.corrcoef(a,b)[0,1])


def _constrain_long_only_weights(weights:Mapping[str,float],sectors:Mapping[str,str],config:FactorConfig)->dict[str,float]:
    """Apply the same unlevered position and sector limits to every risky basket."""
    constrained={symbol:max(0.,min(float(value),config.maximum_weight)) for symbol,value in weights.items() if value>0}
    for sector in sorted({sectors.get(symbol,"unknown") for symbol in constrained}):
        members=[symbol for symbol in constrained if sectors.get(symbol,"unknown")==sector]
        exposure=sum(constrained[symbol] for symbol in members)
        if exposure>config.maximum_sector_weight:
            scale=config.maximum_sector_weight/exposure
            for symbol in members:constrained[symbol]*=scale
    total=sum(constrained.values())
    if total>1:
        constrained={symbol:value/total for symbol,value in constrained.items()}
    return constrained


def build_factor_panel(data:Mapping[str,list[Bar]],benchmark:list[Bar],fundamentals:Sequence[FundamentalObservation],*,
                       lookback:int=20,skip:int=1,reporting_delay_days:int=90,sectors:Mapping[str,str]|None=None,
                       membership:Mapping[date,set[str]]|None=None,rules:UniverseRules=UniverseRules()) -> tuple[list[dict[str,Any]],list[dict[str,Any]]]:
    benchmark_by_date={bar.timestamp.date():bar for bar in benchmark};panel=[];universe=[]
    for decision_date in sorted(benchmark_by_date):
        eligibility=point_in_time_universe(data,decision_date,rules,sectors=sectors,membership=membership)
        universe.extend(eligibility);eligible={row["symbol"]:row for row in eligibility}
        for symbol in sorted(data):
            history=[bar for bar in data[symbol] if bar.timestamp.date()<=decision_date]
            future=[bar for bar in data[symbol] if bar.timestamp.date()>decision_date]
            if not history or not future:continue
            benchmark_history=[bar for bar in benchmark if bar.timestamp.date()<=decision_date]
            observation=fundamental_asof(fundamentals,symbol,decision_date,reporting_delay_days)
            fundamental=observation.values if observation else {}
            for factor in FACTOR_NAMES:
                value,details=calculate_factor(factor,[bar.close for bar in history],[bar.volume for bar in history],
                                               benchmark_prices=[bar.close for bar in benchmark_history],fundamentals=fundamental,
                                               market_cap=fundamental.get("market_cap"),lookback=lookback,skip=skip)
                reason=eligible[symbol]["exclusion_reason"]
                if value is None:reason="|".join(filter(None,(reason,"factor_unavailable")))
                panel.append({"date":decision_date.isoformat(),"symbol":symbol,"factor_name":factor,"raw_value":value,
                              "forward_return":future[0].close/history[-1].close-1,"benchmark_return":future[0].close/history[-1].close-1 if decision_date not in benchmark_by_date else
                              next((bar.close/benchmark_by_date[decision_date].close-1 for bar in benchmark if bar.timestamp.date()>decision_date),0.),
                              "eligibility":eligible[symbol]["eligible"] and value is not None,"exclusion_reason":reason,
                              "data_availability_date":observation.usable_date(reporting_delay_days).isoformat() if observation else "NA",
                              "source_period":observation.fiscal_period_end.isoformat() if observation else "NA",
                              "data_quality_flag":observation.data_quality_flag if observation else "missing_fundamental",
                              "sector":(sectors or {}).get(symbol,"unknown"),"liquidity_measure":details.get("dollar_volume",0.)})
    return panel,universe


def preprocess_panel(panel:Sequence[dict[str,Any]],config:FactorConfig,sectors:Mapping[str,str]|None=None)->list[dict[str,Any]]:
    output=[]
    for date_value in sorted({row["date"] for row in panel}):
        for factor in config.factor_names:
            group=[row for row in panel if row["date"]==date_value and row["factor_name"]==factor]
            values={row["symbol"]:row["raw_value"] if row["eligibility"] else None for row in group}
            use_groups=sectors if config.sector_neutral or factor=="sector_relative_momentum" else None
            transformed=preprocess_cross_section(values,winsorization=config.winsorization,method=config.preprocessing,groups=use_groups)
            by_symbol={row["symbol"]:row for row in transformed};count=len(transformed)
            for source in group:
                item=dict(source);processed=by_symbol.get(source["symbol"])
                if processed:item.update(processed);item["quantile"]=min(config.quantiles,1+(processed["rank"]-1)*config.quantiles//max(count,1))
                else:item.update(clipped_value=None,standardized_score=None,neutralized_score=None,rank=None,quantile=None)
                output.append(item)
    return sorted(output,key=lambda row:(row["date"],row["factor_name"],row["symbol"]))


def _shuffle_targets_within_dates(rows:Sequence[dict[str,Any]],seed:int)->list[dict[str,Any]]:
    """Permute outcomes only within a date/factor cross-section, never across time."""
    output=[dict(row) for row in rows]
    for date_value in sorted({row["date"] for row in output}):
        for factor in sorted({row["factor_name"] for row in output if row["date"]==date_value}):
            group=[row for row in output if row["date"]==date_value and row["factor_name"]==factor]
            if len(group)<2:continue
            digest=hashlib.sha256(f"{seed}|{date_value}|{factor}".encode()).digest();rng=np.random.default_rng(int.from_bytes(digest[:8],"big"))
            outcomes=[row["forward_return"] for row in group];permuted=rng.permutation(outcomes)
            for row,value in zip(group,permuted):row["forward_return"]=float(value)
    return output


def chronological_factor_folds(dates:Sequence[str],config:FactorConfig)->list[dict[str,tuple[str,str]]]:
    unique=sorted(set(dates));test_start=config.train_size+config.embargo+config.validation_size+config.embargo;folds=[]
    while test_start+config.test_size<=len(unique):
        validation_start=test_start-config.embargo-config.validation_size;train_end=validation_start-config.embargo
        train_start=0 if config.expanding else max(0,train_end-config.train_size)
        folds.append({"train":(unique[train_start],unique[train_end-1-config.purge]),"validation":(unique[validation_start],unique[test_start-config.embargo-1-config.purge]),
                      "test":(unique[test_start],unique[test_start+config.test_size-1])})
        test_start+=config.step_size
    if not folds:raise ValueError("insufficient dates for factor folds")
    return folds


def _daily_ic(rows:Sequence[dict[str,Any]])->list[float]:
    output=[]
    for formation_index,date_value in enumerate(sorted({row["date"] for row in rows})):
        group=[row for row in rows if row["date"]==date_value and row["neutralized_score"] is not None]
        if len(group)>=2:output.append(_correlation([row["neutralized_score"] for row in group],[row["forward_return"] for row in group],True))
    return output


def _validation_score(rows:Sequence[dict[str,Any]],config:FactorConfig)->float:
    ics=_daily_ic(rows)
    if not ics:return -math.inf
    daily_top=[]
    for date_value in sorted({row["date"] for row in rows}):
        group=[row for row in rows if row["date"]==date_value and row["quantile"] is not None]
        if group:
            top=max(row["quantile"] for row in group);daily_top.append(float(np.mean([row["forward_return"] for row in group if row["quantile"]==top])-np.mean([row["benchmark_return"] for row in group])))
    mean_ic=float(np.mean(ics));stability=mean_ic/(float(np.std(ics,ddof=1))+1e-12) if len(ics)>1 else 0.
    top_excess=float(np.mean(daily_top)) if daily_top else -math.inf
    risk_adjusted=top_excess/(float(np.std(daily_top,ddof=1))+1e-12) if len(daily_top)>1 else top_excess
    curve=np.cumprod(1+np.asarray(daily_top));drawdown=float(np.min(curve/np.maximum.accumulate(curve)-1)) if len(curve) else -1.
    objectives={"mean_information_coefficient":mean_ic,"information_coefficient_stability":stability,
                "top_quantile_excess_return":top_excess,"risk_adjusted_return":risk_adjusted,
                "turnover_adjusted_return":top_excess-(config.transaction_cost_bps+config.slippage_bps)/10000,
                "drawdown":drawdown,"conservative_composite":mean_ic-float(np.std(ics))-abs(min(drawdown,0))-config.transaction_cost_bps/10000}
    return objectives[config.selection_metric]


def _portfolio(rows:Sequence[dict[str,Any]],factor:str,configuration_id:str,fold:int,config:FactorConfig,regime_by_date:Mapping[str,str],sectors:Mapping[str,str])->tuple[list[dict[str,Any]],list[dict[str,Any]]]:
    daily=[];holdings=[];weights={};equity=peak=1.;last_formation=-config.holding_period
    for formation_index,date_value in enumerate(sorted({row["date"] for row in rows})):
        group=[row for row in rows if row["date"]==date_value and row["factor_name"]==factor and row["neutralized_score"] is not None]
        if not group:continue
        top=max(row["quantile"] for row in group);selected=[row for row in group if row["quantile"]==top]
        scheduled=formation_index%config.rebalance_interval==0
        is_formation=not weights or (scheduled and formation_index-last_formation>=config.holding_period)
        if is_formation:
            last_formation=formation_index
            target=_constrain_long_only_weights({row["symbol"]:1/len(selected) for row in selected},sectors,config)
            cash=1-sum(target.values());target["CASH"]=cash
        else:target=dict(weights)
        all_symbols=sorted(set(weights)|set(target));pre={symbol:weights.get(symbol,0.) for symbol in all_symbols}
        changes={symbol:target.get(symbol,0.)-pre.get(symbol,0.) for symbol in all_symbols}
        for symbol in all_symbols:
            if abs(changes[symbol])<config.no_trade_buffer:target[symbol]=pre[symbol]
        total=sum(target.values());target={symbol:value/total for symbol,value in target.items()}
        turnover=sum(abs(target.get(symbol,0)-pre.get(symbol,0)) for symbol in set(target)|set(pre))/2
        if turnover>config.maximum_turnover:
            scale=config.maximum_turnover/turnover;target={symbol:pre.get(symbol,0)+scale*(target.get(symbol,0)-pre.get(symbol,0)) for symbol in set(target)|set(pre)};turnover=config.maximum_turnover
        cost=turnover*(config.transaction_cost_bps+config.slippage_bps)/10000
        gross=sum(target.get(row["symbol"],0)*row["forward_return"] for row in group);net=(1-cost)*(1+gross)-1
        benchmark=group[0]["benchmark_return"];equity*=1+net;peak=max(peak,equity);bottom=min(row["quantile"] for row in group)
        long_return=np.mean([row["forward_return"] for row in group if row["quantile"]==top]);bottom_return=np.mean([row["forward_return"] for row in group if row["quantile"]==bottom])
        daily.append({"date":date_value,"fold":fold,"factor_name":factor,"configuration_id":configuration_id,"regime":regime_by_date.get(date_value,"unknown"),
                      "gross_return":gross,"net_return":net,"benchmark_return":benchmark,"transaction_cost":cost,"turnover":turnover,"cash_weight":target.get("CASH",0),
                      "portfolio_equity":equity,"drawdown":equity/peak-1,"eligible_symbol_count":len(group),"long_quantile_return":long_return,
                      "bottom_quantile_return":bottom_return,"diagnostic_spread_return":long_return-bottom_return})
        by_symbol={row["symbol"]:row for row in group}
        for symbol in sorted(set(pre)|set(target)):
            source=by_symbol.get(symbol,{})
            holdings.append({"date":date_value,"fold":fold,"factor_name":factor,"configuration_id":configuration_id,"symbol":symbol,
                             "pre_trade_weight":pre.get(symbol,0),"target_weight":target.get(symbol,0),"constrained_weight":target.get(symbol,0),"post_trade_weight":target.get(symbol,0),
                             "simulated_trade":target.get(symbol,0)-pre.get(symbol,0),"cost":cost*abs(target.get(symbol,0)-pre.get(symbol,0))/(2*turnover) if turnover else 0,
                             "factor_score":source.get("neutralized_score"),"factor_rank":source.get("rank"),"quantile":source.get("quantile"),
                             "sector":sectors.get(symbol,"cash"),"liquidity_measure":source.get("liquidity_measure",0),"rebalance_reason":"scheduled_factor_formation" if is_formation else "holding_period"})
        weights=target
    return daily,holdings


def run_factor_research(data:Mapping[str,list[Bar]],benchmark:list[Bar],fundamentals:Sequence[FundamentalObservation],config:FactorConfig=FactorConfig(),*,sectors:Mapping[str,str]|None=None,membership:Mapping[date,set[str]]|None=None,_include_robustness:bool=True)->FactorResearchResult:
    sectors=dict(sectors or {});all_processed=[];configuration_rows=[]
    for order,lookback in enumerate(config.lookbacks,1):
        raw,_=build_factor_panel(data,benchmark,fundamentals,lookback=lookback,skip=config.skip,reporting_delay_days=config.fundamental_delay_days,sectors=sectors,membership=membership)
        processed=preprocess_panel(raw,config,sectors)
        if config.shuffle_targets:processed=_shuffle_targets_within_dates(processed,config.seed)
        cid_prefix=f"L{lookback}"
        for row in processed:row["configuration_id"]=f"{cid_prefix}-{row['factor_name']}";row["lookback"]=lookback
        all_processed.extend(processed)
        for factor in config.factor_names:
            configuration_rows.append({"configuration_id":f"{cid_prefix}-{factor}","factor_definition":factor,"parameters":repr({"lookback":lookback,"skip":config.skip}),
                                       "preprocessing":config.preprocessing,"neutralization":"sector" if config.sector_neutral else "none","universe_rules":repr(UniverseRules()),
                                       "cost_assumption":repr({"transaction_cost_bps":config.transaction_cost_bps,"slippage_bps":config.slippage_bps}),"validation_objective":config.selection_metric,
                                       "attempted":True,"selected":False,"rejection_reason":"","creation_order":len(configuration_rows)+1})
    dates=sorted({row["date"] for row in all_processed});fold_definitions=chronological_factor_folds(dates,config)
    scores_export=[];daily_export=[];holding_export=[];fold_export=[];regime_export=[];pca_export=[];validation_by_config={};ic_by_config={};pca_baseline_returns=[];previous_loadings=None;pca_previous_weights={};fold_regimes={}
    benchmark_dates=[bar.timestamp.date().isoformat() for bar in benchmark];benchmark_returns=np.asarray([right.close/left.close-1 for left,right in zip(benchmark,benchmark[1:])])
    for fold_index,boundaries in enumerate(fold_definitions,1):
        train_end_index=benchmark_dates.index(boundaries["train"][1]);thresholds=fit_regime_thresholds(benchmark_returns[:train_end_index])
        validation_dates=[date_value for date_value in dates if boundaries["validation"][0]<=date_value<=boundaries["validation"][1]]
        test_dates=[date_value for date_value in dates if boundaries["test"][0]<=date_value<=boundaries["test"][1]];regime_by_date={};labels=[];duration=0;prior="unknown"
        for date_value in validation_dates+test_dates:
            index=benchmark_dates.index(date_value);history=benchmark_returns[:index];regime,measures=classify_regime(history,thresholds);duration=duration+1 if regime==prior else 1
            regime_by_date[date_value]=regime;labels.append(regime)
            if date_value in test_dates:
                regime_export.append({"fold":fold_index,"date":date_value,"regime":regime,"prior_regime":prior,"transition":f"{prior}->{regime}","trend_measure":measures["trend"],
                                      "volatility_measure":measures["volatility"],"correlation_measure":measures["correlation"],"threshold_source":"training_only","duration":duration,
                                      "factor_name":"all","factor_return":0.,"benchmark_return":float(benchmark_returns[index]) if index<len(benchmark_returns) else 0.})
            prior=regime
        fold_regimes[fold_index]=regime_by_date
        candidates=[]
        for config_row in configuration_rows:
            cid=config_row["configuration_id"];factor=config_row["factor_definition"]
            validation=[row for row in all_processed if row["configuration_id"]==cid and boundaries["validation"][0]<=row["date"]<=boundaries["validation"][1]]
            score=_validation_score(validation,config);validation_by_config.setdefault(cid,[]).append(score);candidates.append((score,cid,factor))
        selected_cid=max(candidates,key=lambda item:(item[0],item[1]))[1]
        for row in configuration_rows:
            if row["configuration_id"]==selected_cid:row["selected"]=True
        for score,cid,factor in candidates:
            test=[row for row in all_processed if row["configuration_id"]==cid and boundaries["test"][0]<=row["date"]<=boundaries["test"][1]]
            daily,holdings=_portfolio(test,factor,cid,fold_index,config,regime_by_date,sectors);daily_export.extend(daily);holding_export.extend(holdings)
            ics=_daily_ic(test);ic=float(np.mean(ics)) if ics else 0.;ic_by_config.setdefault(cid,[]).extend(ics)
            net=[row["net_return"] for row in daily];gross=[row["gross_return"] for row in daily];bench=[row["benchmark_return"] for row in daily]
            metrics=risk_metrics(net,benchmark_returns=bench) if net else {"annualized_volatility":0,"sharpe":0,"maximum_drawdown":0}
            fold_export.append({"fold":fold_index,"factor_name":factor,"configuration_id":cid,"train_dates":"..".join(boundaries["train"]),"validation_dates":"..".join(boundaries["validation"]),
                                "test_dates":"..".join(boundaries["test"]),"selected":cid==selected_cid,"selection_metric":config.selection_metric,"validation_score":score,
                                "test_information_coefficient":ic,"gross_return":float(np.prod(1+np.asarray(gross))-1) if gross else 0,"net_return":float(np.prod(1+np.asarray(net))-1) if net else 0,
                                "benchmark_return":float(np.prod(1+np.asarray(bench))-1) if bench else 0,"turnover":sum(row["turnover"] for row in daily),"cost":sum(row["transaction_cost"] for row in daily),
                                "volatility":metrics["annualized_volatility"],"Sharpe_ratio":metrics["sharpe"],"maximum_drawdown":metrics["maximum_drawdown"],
                                "regime_coverage":len(set(row["regime"] for row in daily)),"symbol_count":len(set(row["symbol"] for row in test))})
            for row in test:
                export={"date":row["date"],"symbol":row["symbol"],"fold":fold_index,"eligibility":row["eligibility"],"exclusion_reason":row["exclusion_reason"],
                        "factor_name":factor,"raw_value":row["raw_value"],"clipped_value":row["clipped_value"],"standardized_score":row["standardized_score"],
                        "neutralized_score":row["neutralized_score"],"rank":row["rank"],"quantile":row["quantile"],"data_availability_date":row["data_availability_date"],
                        "source_period":row["source_period"],"regime":regime_by_date.get(row["date"],"unknown"),"data_quality_flag":row["data_quality_flag"]};scores_export.append(export)
        # Training-only PCA on symbols present throughout training.
        symbols=sorted(symbol for symbol,bars in data.items() if sum(boundaries["train"][0]<=bar.timestamp.date().isoformat()<=boundaries["train"][1] for bar in bars)>config.train_size//2)
        return_maps={}
        for symbol in symbols:
            bars=[bar for bar in data[symbol] if boundaries["train"][0]<=bar.timestamp.date().isoformat()<=boundaries["train"][1]]
            return_maps[symbol]={right.timestamp.date().isoformat():right.close/left.close-1 for left,right in zip(bars,bars[1:])}
        common_train_dates=sorted(set.intersection(*(set(values) for values in return_maps.values()))) if return_maps else []
        if common_train_dates:
            matrix=np.asarray([[return_maps[symbol][date_value] for symbol in symbols] for date_value in common_train_dates]);pca=compute_pca(matrix,min(2,len(symbols)),train_size=len(matrix),symbols=symbols)
            components=np.atleast_2d(pca["components"])
            if components[0].sum()<0:components[0]*=-1
            current_loadings={symbol:float(components[0][index]) for index,symbol in enumerate(symbols)}
            stability=0.0
            if previous_loadings:
                common=sorted(set(previous_loadings)&set(current_loadings));stability=_correlation([previous_loadings[symbol] for symbol in common],[current_loadings[symbol] for symbol in common]) if len(common)>1 else 0.0
                if stability<0:
                    components[0]*=-1;current_loadings={symbol:float(components[0][index]) for index,symbol in enumerate(symbols)};stability=-stability
            for component_index,component in enumerate(components):
                for symbol_index,symbol in enumerate(symbols):pca_export.append({"fold":fold_index,"component":component_index+1,"explained_variance_ratio":pca["explained_variance_ratio"][component_index],
                    "symbol_or_factor":symbol,"loading":component[symbol_index],"interpretable_factor":"unlabeled","correlation":0.,"stability_measure":stability,"train_or_test":"train","warning":"High explained variance is not predictive evidence."})
            for component_index,component in enumerate(components):
                for factor in config.factor_names:
                    averages=[];loading_values=[]
                    for symbol_index,symbol in enumerate(symbols):
                        values=[row["neutralized_score"] for row in all_processed if row["symbol"]==symbol and row["factor_name"]==factor and boundaries["train"][0]<=row["date"]<=boundaries["train"][1] and row["neutralized_score"] is not None]
                        if values:averages.append(float(np.mean(values)));loading_values.append(float(component[symbol_index]))
                    correlation=_correlation(loading_values,averages) if len(averages)>1 else 0.
                    pca_export.append({"fold":fold_index,"component":component_index+1,"explained_variance_ratio":pca["explained_variance_ratio"][component_index],"symbol_or_factor":"factor_correlation",
                                       "loading":0.,"interpretable_factor":factor,"correlation":correlation,"stability_measure":stability,"train_or_test":"train","warning":"Correlation does not assign an economic label."})
            raw=np.maximum(components[0],0)
            if raw.sum()==0:raw=np.abs(components[0])
            raw=raw/raw.sum();weights=_constrain_long_only_weights({symbol:raw[index] for index,symbol in enumerate(symbols)},sectors,config)
            turnover=sum(abs(weights.get(symbol,0)-pca_previous_weights.get(symbol,0)) for symbol in set(weights)|set(pca_previous_weights))/2
            cost=turnover*(config.transaction_cost_bps+config.slippage_bps)/10000
            for position,date_value in enumerate(test_dates):
                gross=0.
                for symbol,weight in weights.items():
                    bars=data[symbol];by_date={bar.timestamp.date().isoformat():index for index,bar in enumerate(bars)};idx=by_date.get(date_value)
                    gross+=weight*(bars[idx+1].close/bars[idx].close-1 if idx is not None and idx+1<len(bars) else 0.)
                pca_baseline_returns.append((1-(cost if position==0 else 0))*(1+gross)-1)
            previous_loadings=current_loadings;pca_previous_weights=weights
    statistics=[];p_values=[];stat_sources=[]
    for cid in sorted(ic_by_config):
        inference=mean_inference(ic_by_config[cid]);low,high=block_bootstrap(ic_by_config[cid],samples=config.bootstrap_samples,seed=config.bootstrap_seed)
        inference["confidence_interval_low"],inference["confidence_interval_high"]=low,high;p_values.append(inference["raw_p_value"]);stat_sources.append((cid,inference))
    adjustments=adjust_p_values(p_values,config.significance_level)
    for hypothesis_index,((cid,inference),adjustment) in enumerate(zip(stat_sources,adjustments),1):
        factor=cid.split("-",1)[1];statistics.append({"hypothesis_family":"economic_factors","hypothesis_id":hypothesis_index,"factor_name":factor,"configuration_id":cid,"metric":"mean_spearman_ic",
            **inference,**adjustment,"method":"date_clustered_mean_and_block_bootstrap","warning":inference["warning"] or "Association is not causation."})
    selected_ids={row["configuration_id"] for row in fold_export if row["selected"]} if _include_robustness else set()
    robustness=[]
    for cid in sorted(selected_ids):
        base=[row for row in fold_export if row["configuration_id"]==cid];path=[row for row in daily_export if row["configuration_id"]==cid]
        gross=float(np.prod(1+np.asarray([row["gross_return"] for row in path]))-1) if path else 0.;net=float(np.prod(1+np.asarray([row["net_return"] for row in path]))-1) if path else 0.;ic=float(np.mean([row["test_information_coefficient"] for row in base]))
        doubled=[(1-2*row["transaction_cost"])*(1+row["gross_return"])-1 for row in path];alt_net=float(np.prod(1+np.asarray(doubled))-1) if doubled else 0.
        robustness.append({"factor_name":cid.split("-",1)[1],"base_configuration_id":cid,"robustness_test":"higher_cost","changed_parameter":"all_in_cost_bps",
                           "original_value":config.transaction_cost_bps+config.slippage_bps,"alternative_value":2*(config.transaction_cost_bps+config.slippage_bps),"gross_result":gross,"net_result":alt_net,
                           "information_coefficient":ic,"turnover":sum(row["turnover"] for row in path),"sign_changed":np.sign(alt_net)!=np.sign(net),
                           "conclusion":"fragile" if np.sign(alt_net)!=np.sign(net) else "unchanged sign","_base_net_result":net,"_base_ic":ic})
    regime_lookup={(row["fold"],row["date"]):row["regime"] for row in regime_export}
    def refit_variant(excluded_symbol:str|None=None,excluded_fold:int|None=None,excluded_regime:str|None=None)->tuple[float,float,float,float,str]:
        variant_daily=[];variant_ics=[];selected_names=[]
        for fold_index,boundaries in enumerate(fold_definitions,1):
            if fold_index==excluded_fold:continue
            candidates=[]
            for config_row in configuration_rows:
                cid=config_row["configuration_id"];validation=[row for row in all_processed if row["configuration_id"]==cid and row["symbol"]!=excluded_symbol and boundaries["validation"][0]<=row["date"]<=boundaries["validation"][1]
                    and (excluded_regime is None or fold_regimes[fold_index].get(row["date"],"unknown")!=excluded_regime)]
                candidates.append((_validation_score(validation,config),cid,config_row["factor_definition"]))
            _,cid,factor=max(candidates,key=lambda item:(item[0],item[1]));selected_names.append(f"{fold_index}:{cid}")
            test=[row for row in all_processed if row["configuration_id"]==cid and row["symbol"]!=excluded_symbol and boundaries["test"][0]<=row["date"]<=boundaries["test"][1]
                  and (excluded_regime is None or regime_lookup.get((fold_index,row["date"]),"unknown")!=excluded_regime)]
            regimes={row["date"]:regime_lookup.get((fold_index,row["date"]),"unknown") for row in test};daily,_=_portfolio(test,factor,cid,fold_index,config,regimes,sectors)
            variant_daily.extend(daily);variant_ics.extend(_daily_ic(test))
        gross=float(np.prod(1+np.asarray([row["gross_return"] for row in variant_daily]))-1) if variant_daily else 0.;net=float(np.prod(1+np.asarray([row["net_return"] for row in variant_daily]))-1) if variant_daily else 0.
        return gross,net,float(np.mean(variant_ics)) if variant_ics else 0.,sum(row["turnover"] for row in variant_daily),"|".join(selected_names)
    base_net=baselines.get("selected_factor_net",0.) if "baselines" in locals() else float(np.prod(1+np.asarray([row["net_return"] for row in daily_export if any(row["fold"]==fold["fold"] and row["configuration_id"]==fold["configuration_id"] and fold["selected"] for fold in fold_export)]))-1)
    for test_name,parameter,alternatives in ((("leave_one_symbol_out","symbol",sorted(data)),("leave_one_fold_out","fold",list(range(1,len(fold_definitions)+1))),
                                              ("leave_one_regime_out","regime",sorted({row["regime"] for row in regime_export}))) if _include_robustness else ()):
        for alternative in alternatives:
            gross,net,ic,turnover,selected=refit_variant(excluded_symbol=alternative if parameter=="symbol" else None,excluded_fold=alternative if parameter=="fold" else None,excluded_regime=alternative if parameter=="regime" else None)
            robustness.append({"factor_name":"walk_forward_selection","base_configuration_id":selected,"robustness_test":test_name,"changed_parameter":parameter,"original_value":"all","alternative_value":alternative,
                               "gross_result":gross,"net_result":net,"information_coefficient":ic,"turnover":turnover,"sign_changed":np.sign(net)!=np.sign(base_net),"conclusion":"fragile" if np.sign(net)!=np.sign(base_net) else "unchanged sign"})
    selected_daily=[row for row in daily_export if any(row["fold"]==fold["fold"] and row["configuration_id"]==fold["configuration_id"] and fold["selected"] for fold in fold_export)]
    net_selected=[row["net_return"] for row in selected_daily];bench_selected={row["date"]:row["benchmark_return"] for row in selected_daily}
    evaluated_dates=sorted(bench_selected);base_configuration=configuration_rows[0]["configuration_id"]
    base_rows=[row for row in all_processed if row["configuration_id"]==base_configuration and row["date"] in evaluated_dates and row["eligibility"]]
    equal_daily=[];inverse_daily=[];phase4_daily=[];shuffled_daily=[];baseline_gross={name:[] for name in ("equal_weight","inverse_volatility","phase4_rule","shuffled_factor")};previous={name:{} for name in baseline_gross};rng=np.random.default_rng(config.seed)
    def apply_baseline(name:str,group:list[dict[str,Any]],target:dict[str,float])->float:
        for sector in sorted(set(sectors.get(symbol,"unknown") for symbol in target)):
            members=[symbol for symbol in target if sectors.get(symbol,"unknown")==sector];exposure=sum(target[symbol] for symbol in members)
            if exposure>config.maximum_sector_weight:
                for symbol in members:target[symbol]*=config.maximum_sector_weight/exposure
        turnover=sum(abs(target.get(symbol,0)-previous[name].get(symbol,0)) for symbol in set(target)|set(previous[name]))/2
        cost=turnover*(config.transaction_cost_bps+config.slippage_bps)/10000;gross=sum(target.get(row["symbol"],0)*row["forward_return"] for row in group);previous[name]=target;baseline_gross[name].append(gross)
        return (1-cost)*(1+gross)-1
    last_baseline_formation=-config.holding_period
    for formation_index,date_value in enumerate(evaluated_dates):
        group=[row for row in base_rows if row["date"]==date_value]
        if not group:continue
        formation=formation_index%config.rebalance_interval==0 and formation_index-last_baseline_formation>=config.holding_period
        if formation:last_baseline_formation=formation_index
        equal_target={row["symbol"]:1/len(group) for row in group} if formation or not previous["equal_weight"] else dict(previous["equal_weight"]);equal_target=_constrain_long_only_weights(equal_target,sectors,config);equal_daily.append(apply_baseline("equal_weight",group,equal_target))
        inverse=[]
        for row in group:
            history=[bar.close for bar in data[row["symbol"]] if bar.timestamp.date().isoformat()<date_value][-21:]
            volatility=np.std(np.asarray(history[1:])/np.asarray(history[:-1])-1,ddof=1) if len(history)>2 else 1.
            inverse.append(1/max(volatility,1e-8))
        inverse=np.asarray(inverse)/sum(inverse);inverse_target={row["symbol"]:float(inverse[index]) for index,row in enumerate(group)} if formation or not previous["inverse_volatility"] else dict(previous["inverse_volatility"]);inverse_target=_constrain_long_only_weights(inverse_target,sectors,config);inverse_daily.append(apply_baseline("inverse_volatility",group,inverse_target))
        positive=[row for row in group if row["raw_value"] is not None and row["raw_value"]>0]
        phase_target=({row["symbol"]:1/len(positive) for row in positive} if positive else {}) if formation or not previous["phase4_rule"] else dict(previous["phase4_rule"]);phase_target=_constrain_long_only_weights(phase_target,sectors,config);phase4_daily.append(apply_baseline("phase4_rule",group,phase_target))
        if formation or not previous["shuffled_factor"]:shuffled=list(group);rng.shuffle(shuffled);take=max(1,len(shuffled)//config.quantiles);chosen=shuffled[-take:];shuffle_target={row["symbol"]:1/len(chosen) for row in chosen}
        else:shuffle_target=dict(previous["shuffled_factor"])
        shuffle_target=_constrain_long_only_weights(shuffle_target,sectors,config);shuffled_daily.append(apply_baseline("shuffled_factor",group,shuffle_target))
    benchmark_values=list(bench_selected.values());benchmark_net=[(1-(config.transaction_cost_bps+config.slippage_bps)/10000)*(1+value)-1 if index==0 else value for index,value in enumerate(benchmark_values)]
    baselines={"cash":0.,"benchmark":float(np.prod(1+np.asarray(benchmark_net))-1) if benchmark_net else 0.,
               "selected_factor_gross":float(np.prod(1+np.asarray([row["gross_return"] for row in selected_daily]))-1) if selected_daily else 0.,
               "selected_factor_net":float(np.prod(1+np.asarray(net_selected))-1) if net_selected else 0.}
    baselines.update(equal_weight=float(np.prod(1+np.asarray(equal_daily))-1),inverse_volatility=float(np.prod(1+np.asarray(inverse_daily))-1),
                     phase4_rule=float(np.prod(1+np.asarray(phase4_daily))-1),shuffled_factor=float(np.prod(1+np.asarray(shuffled_daily))-1),
                     pca_factor=float(np.prod(1+np.asarray(pca_baseline_returns))-1) if pca_baseline_returns else 0.)
    base_selected="|".join(f"{row['fold']}:{row['configuration_id']}" for row in fold_export if row["selected"])
    base_ic=float(np.mean([row["test_information_coefficient"] for row in fold_export if row["selected"]]))
    def selection_changed(base_signature:str,variant_signature:str)->bool:
        def parse(signature:str)->dict[str,str]:
            output={}
            for index,item in enumerate(filter(None,signature.split("|")),1):
                if ":" in item:fold,cid=item.split(":",1);output[fold]=cid
                else:output[str(index)]=item
            return output
        base_map,variant_map=parse(base_signature),parse(variant_signature);common=set(base_map)&set(variant_map)
        return not common or any(base_map[key]!=variant_map[key] for key in common)
    for row in robustness:
        variant_selected=base_selected if row["robustness_test"]=="higher_cost" else row.get("base_configuration_id","");row.update(variant_selected_configurations=variant_selected,experiment_type="full_walk_forward_refit" if row["robustness_test"].startswith("leave_one") else "path_only_cost_recalculation",
            selected_configuration_changed=selection_changed(base_selected,variant_selected),material_ic_change=abs(float(row["information_coefficient"])-float(row.get("_base_ic",base_ic)))>=.05,
            material_net_change=abs(float(row["net_result"])-float(row.get("_base_net_result",baselines["selected_factor_net"])))>=.05,
            parameter_or_data_dependence=(selection_changed(base_selected,variant_selected) or bool(row["sign_changed"]) or abs(float(row["information_coefficient"])-float(row.get("_base_ic",base_ic)))>=.05 or abs(float(row["net_result"])-float(row.get("_base_net_result",baselines["selected_factor_net"])))>=.05))
    if _include_robustness:
        all_symbols=set(data);first_membership_date=min(membership) if membership else min(bar.timestamp.date() for bars in data.values() for bar in bars)
        continuous={symbol for symbol,bars in data.items() if len(bars)==max(map(len,data.values()))}
        restricted_membership={first_membership_date:continuous}
        delisted_membership={first_membership_date:all_symbols}
        delayed_fundamentals=[replace(item,publication_date=item.publication_date+timedelta(days=30) if item.publication_date else None,
            availability_date=item.availability_date+timedelta(days=30) if item.availability_date else None) for item in fundamentals]
        missing_data={symbol:[bar for index,bar in enumerate(bars) if not (symbol=="MSFT" and index>=60 and index%13==0)] for symbol,bars in data.items()}
        benchmark_return_by_date={right.timestamp.date():right.close/left.close-1 for left,right in zip(benchmark,benchmark[1:])}
        shocked_data={}
        for symbol,bars in data.items():
            rebuilt=[bars[0]];prior=bars[0].close
            for left,right in zip(bars,bars[1:]):
                own=right.close/left.close-1;common=benchmark_return_by_date.get(right.timestamp.date(),own);ret=.85*common+.15*own;close=max(.01,prior*(1+ret))
                rebuilt.append(Bar(right.timestamp,prior,max(prior,close)*1.001,min(prior,close)*.999,close,right.volume));prior=close
            shocked_data[symbol]=rebuilt
        variant_specs=[
            ("alternative_factor_lookback","lookbacks",repr(config.lookbacks),"(5, 15)",replace(config,lookbacks=(5,15)),data,fundamentals,membership),
            ("alternative_holding_period","holding_period",config.holding_period,3,replace(config,holding_period=3),data,fundamentals,membership),
            ("alternative_rebalance_cadence","rebalance_interval",config.rebalance_interval,5,replace(config,rebalance_interval=5),data,fundamentals,membership),
            ("alternative_winsorization","winsorization",config.winsorization,.1,replace(config,winsorization=.1),data,fundamentals,membership),
            ("rank_vs_zscore","preprocessing",config.preprocessing,"rank",replace(config,preprocessing="rank"),data,fundamentals,membership),
            ("sector_neutral_toggle","sector_neutral",config.sector_neutral,not config.sector_neutral,replace(config,sector_neutral=not config.sector_neutral),data,fundamentals,membership),
            ("alternative_position_cap","maximum_weight",config.maximum_weight,.25,replace(config,maximum_weight=.25),data,fundamentals,membership),
            ("higher_slippage","slippage_bps",config.slippage_bps,10.,replace(config,slippage_bps=10.),data,fundamentals,membership),
            ("restricted_continuous_history_universe","membership","point_in_time","continuous_history_only",config,data,fundamentals,restricted_membership),
            ("delayed_fundamental_availability","fundamental_availability","observed","plus_30_days",config,data,delayed_fundamentals,membership),
            ("delisted_symbol_inclusion","membership","point_in_time","include_until_data_ends",config,data,fundamentals,delisted_membership),
            ("missing_data_perturbation","MSFT_bars","complete","remove_every_13th_after_day_60",config,missing_data,fundamentals,membership),
            ("correlation_shock","return_mixture","observed","85pct_common_benchmark",config,shocked_data,fundamentals,membership),
            ("temporally_valid_shuffled_targets","forward_returns","observed","within_date_permutation",replace(config,shuffle_targets=True),data,fundamentals,membership)]
        for test_name,parameter,original,alternative,variant_config,variant_data,variant_fundamentals,variant_membership in variant_specs:
            variant=run_factor_research(variant_data,benchmark,variant_fundamentals,variant_config,sectors=sectors,membership=variant_membership,_include_robustness=False)
            chosen=[row for row in variant.datasets["folds"] if row["selected"]];selected="|".join(f"{row['fold']}:{row['configuration_id']}" for row in chosen)
            ic=float(np.mean([row["test_information_coefficient"] for row in chosen]));net=variant.baselines["selected_factor_net"];gross=variant.baselines["selected_factor_gross"]
            variant_daily=[row for row in variant.datasets["daily"] if any(row["fold"]==fold["fold"] and row["configuration_id"]==fold["configuration_id"] for fold in chosen)]
            changed=selection_changed(base_selected,selected);sign_changed=np.sign(net)!=np.sign(baselines["selected_factor_net"]);material_ic=abs(ic-base_ic)>=.05;material_net=abs(net-baselines["selected_factor_net"])>=.05
            robustness.append({"factor_name":"walk_forward_selection","base_configuration_id":base_selected,"variant_selected_configurations":selected,"robustness_test":test_name,"experiment_type":"full_walk_forward_refit",
                "changed_parameter":parameter,"original_value":original,"alternative_value":alternative,"gross_result":gross,"net_result":net,"information_coefficient":ic,
                "turnover":sum(row["turnover"] for row in variant_daily),"selected_configuration_changed":changed,"sign_changed":sign_changed,"material_ic_change":material_ic,
                "material_net_change":material_net,"parameter_or_data_dependence":changed or sign_changed or material_ic or material_net,
                "conclusion":"dependent" if changed or sign_changed or material_ic or material_net else "stable within materiality thresholds"})
    survived=sum(bool(row["rejected_adjusted"]) for row in statistics);conclusion="potentially robust but unconfirmed" if survived and baselines["selected_factor_net"]>=0 else ("rejected after multiple-testing correction" if survived==0 else "unstable")
    surviving_symbols=sorted(symbol for symbol,bars in data.items() if len(bars)==max(map(len,data.values())))
    correlation_matrix=np.column_stack([[right.close/left.close-1 for left,right in zip(data[symbol],data[symbol][1:])] for symbol in surviving_symbols])
    regression_rows=[row for row in all_processed if row["configuration_id"].startswith(f"L{config.lookbacks[0]}-")]
    regression_factors=[name for name in ("momentum","value","quality","low_volatility","liquidity") if name in config.factor_names]
    regressions=date_level_factor_regression(regression_rows,regression_factors) if regression_factors else []
    finite_conditions=[row["condition_number"] for row in regressions if np.isfinite(row["condition_number"])]
    diagnostics={"transition_analysis":transition_analysis([row["regime"] for row in regime_export]),"dynamic_correlations":dynamic_correlation(correlation_matrix,20),
                 "factor_return_regression":regressions,"factor_return_regression_instability":{"maximum_condition_number":max(finite_conditions,default=float("inf")),
                     "ill_conditioned_date_count":sum(np.isfinite(row["condition_number"]) and row["condition_number"]>1e6 for row in regressions),
                     "insufficient_cross_section_date_count":sum(row["warning"]=="insufficient cross-section" for row in regressions),"date_count":len(regressions)},"hypotheses":len(statistics),
                 "raw_significant":sum(bool(row["rejected_raw"]) for row in statistics),"adjusted_survivors":survived,
                 "permutation_example":permutation_p_value([row["neutralized_score"] for row in all_processed if row["neutralized_score"] is not None][:100],
                                                         [row["forward_return"] for row in all_processed if row["neutralized_score"] is not None][:100],seed=config.seed),
                 "no_signal_experiment":no_signal_experiment(config.seed)}
    datasets={"scores":scores_export,"daily":daily_export,"holdings":holding_export,"folds":fold_export,"regimes":regime_export,"statistics":statistics,
              "configurations":configuration_rows,"robustness":robustness,"pca":pca_export}
    warnings=["Multiple testing and data snooping can produce false discoveries.","Factor labels, PCA components, and coefficients are not causal evidence.",
              "Historical diversification and correlations can fail during crises."]
    limitations=["Synthetic data and fundamentals","Small cross-section","Simplified cost and capacity model","Top-minus-bottom spread is diagnostic only",
                 "PCA comparison is exposure-oriented and not economically labeled","No correction for unknown real-world survivorship bias"]
    return FactorResearchResult(datasets,baselines,diagnostics,warnings,limitations,conclusion)


def synthetic_factor_data(seed:int=7)->tuple[dict[str,list[Bar]],list[Bar],list[FundamentalObservation],dict[str,str],dict[date,set[str]]]:
    names=("AAPL","MSFT","GOOG","XOM","JPM","DELISTED");data={name:synthetic_bars(260 if name!="DELISTED" else 190,seed+index) for index,name in enumerate(names)}
    benchmark=synthetic_bars(260,seed+30);fundamentals=[]
    for index,name in enumerate(names):
        for day in (0,90,180):
            fiscal=date(2019,12,31)+timedelta(days=day);publication=fiscal+timedelta(days=45)
            fundamentals.append(FundamentalObservation(name,fiscal,{"market_cap":1000*(index+1)*(1+day/365),"book_equity":300+index*20,"earnings":50-index,
                "sales":500+index*30,"cash_flow":45+index,"profitability":.1+index*.01,"roe":.08+index*.005,"gross_profitability":.2,
                "operating_margin":.12,"earnings_stability":.8,"accruals":.03,"leverage":.2+index*.02},publication_date=publication,availability_date=publication))
    sectors={"AAPL":"technology","MSFT":"technology","GOOG":"communications","XOM":"energy","JPM":"financials","DELISTED":"industrials"}
    membership={date(2020,1,1):set(names),date(2020,7,10):set(names)-{"DELISTED"}}
    return data,benchmark,fundamentals,sectors,membership


def no_signal_experiment(seed:int=7,hypotheses:int=20)->dict[str,float|int]:
    """Independent synthetic factor scores and forward returns with no planted relationship."""
    rng=np.random.default_rng(seed);dates=120;symbols=8
    outcomes=rng.normal(0,.01,(dates,symbols));scores=rng.normal(size=(hypotheses,dates,symbols))
    validation=slice(60,90);test=slice(90,120);validation_ic=[]
    for hypothesis in range(hypotheses):validation_ic.append(float(np.mean([_correlation(scores[hypothesis,index],outcomes[index],True) for index in range(*validation.indices(dates))])))
    selected=int(np.argmax(validation_ic));test_ics=[_correlation(scores[selected,index],outcomes[index],True) for index in range(*test.indices(dates))]
    daily=[];previous=set()
    for index in range(*test.indices(dates)):
        chosen=set(np.argsort(scores[selected,index])[-max(1,symbols//3):]);turnover=len(chosen.symmetric_difference(previous))/(2*len(chosen)) if previous else 1.
        gross=float(np.mean(outcomes[index,list(chosen)]));cost=turnover*12/10000;daily.append((1-cost)*(1+gross)-1);previous=chosen
    p_values=[]
    for hypothesis in range(hypotheses):
        values=[_correlation(scores[hypothesis,index],outcomes[index],True) for index in range(*test.indices(dates))];p_values.append(float(mean_inference(values)["raw_p_value"]))
    adjusted=adjust_p_values(p_values)
    return {"declared_hypotheses":hypotheses,"selected_hypothesis":selected,"validation_ic":validation_ic[selected],"test_ic":float(np.mean(test_ics)),
            "net_return":float(np.prod(1+np.asarray(daily))-1),"raw_significant":sum(item["rejected_raw"] for item in adjusted),
            "fdr_survivors":sum(item["rejected_adjusted"] for item in adjusted)}


def synthetic_dataset_hash(data:Mapping[str,list[Bar]],benchmark:list[Bar],fundamentals:Sequence[FundamentalObservation])->str:
    content={"bars":{symbol:[bar.to_row() for bar in bars] for symbol,bars in sorted(data.items())},"benchmark":[bar.to_row() for bar in benchmark],
             "fundamentals":[{"symbol":item.symbol,"fiscal_period_end":item.fiscal_period_end.isoformat(),"publication_date":item.publication_date.isoformat() if item.publication_date else None,
                              "availability_date":item.availability_date.isoformat() if item.availability_date else None,"values":dict(sorted(item.values.items()))} for item in fundamentals]}
    return hashlib.sha256(json.dumps(content,sort_keys=True,separators=(",",":"),default=str).encode()).hexdigest().upper()
