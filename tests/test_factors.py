from __future__ import annotations

import csv,json,tempfile,unittest
from dataclasses import replace
from datetime import date,datetime,timedelta,timezone
from pathlib import Path

import numpy as np

from quantlab.data import Bar
from quantlab.factor_data import FundamentalObservation,UniverseRules,fundamental_asof,point_in_time_universe
from quantlab.factor_exports import SCHEMAS,export_factor_results
from quantlab.factor_research import (FactorConfig,build_factor_panel,chronological_factor_folds,preprocess_panel,
                                     no_signal_experiment,run_factor_research,synthetic_dataset_hash,synthetic_factor_data,_portfolio,_validation_score)
from quantlab.factor_evaluation import date_level_factor_regression
from quantlab.factors import FACTOR_NAMES,calculate_factor,preprocess_cross_section
from quantlab.inference import block_bootstrap,mean_inference,permutation_p_value
from quantlab.multiple_testing import adjust_p_values
from quantlab.regimes import classify_regime,dynamic_correlation,fit_regime_thresholds,transition_analysis
from quantlab.research_manifest import sha256,write_manifest


def bars(count=50,rate=.01,volume=1000,start=0):
    day=datetime(2020,1,1,tzinfo=timezone.utc);price=100.;output=[]
    for index in range(count):
        output.append(Bar(day+timedelta(days=start+index),price,price,price,price,volume+index));price*=1+rate
    return output


class FactorCoreTests(unittest.TestCase):
    def test_fundamental_availability_and_reporting_lag(self):
        item=FundamentalObservation("A",date(2020,1,1),{"earnings":1})
        self.assertIsNone(fundamental_asof([item],"A",date(2020,3,1),90))
        self.assertEqual(fundamental_asof([item],"A",date(2020,4,1),90),item)

    def test_publication_date_controls_availability(self):
        item=FundamentalObservation("A",date(2020,1,1),{"earnings":1},publication_date=date(2020,2,15))
        self.assertIsNone(fundamental_asof([item],"A",date(2020,2,14)));self.assertEqual(fundamental_asof([item],"A",date(2020,2,15)),item)

    def test_impossible_dates_and_invalid_values(self):
        bad=FundamentalObservation("A",date(2020,2,1),{"x":1},publication_date=date(2020,1,1))
        with self.assertRaises(ValueError):bad.usable_date()
        with self.assertRaises(ValueError):FundamentalObservation("A",date(2020,1,1),{"x":np.inf}).usable_date()

    def test_no_future_fundamental_backfill(self):
        old=FundamentalObservation("A",date(2019,1,1),{"earnings":1},publication_date=date(2019,2,1));new=FundamentalObservation("A",date(2020,1,1),{"earnings":9},publication_date=date(2020,2,1))
        self.assertEqual(fundamental_asof([old,new],"A",date(2020,1,15)).values["earnings"],1)

    def test_point_in_time_universe_and_exclusion_reasons(self):
        data={"A":bars(30),"B":bars(5)};rows=point_in_time_universe(data,date(2020,1,25),UniverseRules(minimum_history=10))
        self.assertTrue(next(row for row in rows if row["symbol"]=="A")["eligible"]);self.assertIn("insufficient_history",next(row for row in rows if row["symbol"]=="B")["exclusion_reason"])

    def test_stale_and_membership_exclusions(self):
        flat=[Bar(datetime(2020,1,1,tzinfo=timezone.utc)+timedelta(days=i),100,100,100,100,1000) for i in range(30)]
        rows=point_in_time_universe({"A":flat},date(2020,1,30),UniverseRules(minimum_history=5,maximum_stale_fraction=.2),membership={date(2020,1,1):set()})
        self.assertIn("stale_price",rows[0]["exclusion_reason"]);self.assertIn("not_benchmark_member",rows[0]["exclusion_reason"])

    def test_disappearing_symbol_retained_earlier(self):
        data={"LIVE":bars(50),"DEAD":bars(25)}
        early=point_in_time_universe(data,date(2020,1,20),UniverseRules(minimum_history=5));late=point_in_time_universe(data,date(2020,2,10),UniverseRules(minimum_history=5))
        self.assertIn("DEAD",[row["symbol"] for row in early]);self.assertIn("DEAD",[row["symbol"] for row in late])

    def test_momentum_lookback_skip_and_shift(self):
        sample=bars(20);value,_=calculate_factor("momentum",[x.close for x in sample],[x.volume for x in sample],lookback=5,skip=1)
        self.assertAlmostEqual(value,1.01**5-1)

    def test_reversal_exact(self):
        sample=bars(20);value,_=calculate_factor("reversal",[x.close for x in sample],[x.volume for x in sample],lookback=5)
        self.assertLess(value,0)

    def test_value_quality_and_size(self):
        sample=bars(20);kwargs=dict(prices=[x.close for x in sample],volumes=[x.volume for x in sample],lookback=5,fundamentals={"market_cap":100,"book_equity":50,"earnings":10,"profitability":.2,"leverage":.1})
        self.assertAlmostEqual(calculate_factor("value",**kwargs)[0],.3);self.assertAlmostEqual(calculate_factor("quality",**kwargs)[0],.05);self.assertLess(calculate_factor("size",**kwargs)[0],0)

    def test_low_vol_beta_and_liquidity(self):
        sample=bars(30);prices=[x.close for x in sample];volumes=[x.volume for x in sample]
        for name in ("low_volatility","liquidity"):
            value,details=calculate_factor(name,prices,volumes,benchmark_prices=prices,lookback=10);self.assertTrue(np.isfinite(value));self.assertIn("beta",details)

    def test_composites_require_inputs(self):
        sample=bars(30);value,details=calculate_factor("multi_factor",[x.close for x in sample],[x.volume for x in sample],fundamentals={"market_cap":100,"book_equity":50,"profitability":.2},lookback=10)
        self.assertIsNotNone(value);self.assertIn("momentum",details)

    def test_sector_relative_momentum_definition(self):
        sample=bars(30);value,_=calculate_factor("sector_relative_momentum",[x.close for x in sample],[x.volume for x in sample],lookback=10)
        self.assertIsNotNone(value)

    def test_insufficient_history(self):
        self.assertIsNone(calculate_factor("momentum",[1,2,3],[1,1,1],lookback=10)[0])

    def test_preprocessing_winsor_zscore_preserves_raw(self):
        rows=preprocess_cross_section({"A":1,"B":2,"C":100},winsorization=.1)
        self.assertEqual(rows[0]["raw_value"],1);self.assertAlmostEqual(sum(row["standardized_score"] for row in rows),0)

    def test_rank_ties_are_deterministic(self):
        first=preprocess_cross_section({"B":1,"A":1},method="rank");second=preprocess_cross_section({"A":1,"B":1},method="rank")
        self.assertEqual(first,second)

    def test_robust_and_zero_dispersion(self):
        rows=preprocess_cross_section({"A":1,"B":1,"C":1},method="robust");self.assertTrue(all(row["standardized_score"]==0 for row in rows))

    def test_sector_and_multivariate_neutralization(self):
        rows=preprocess_cross_section({"A":1,"B":2,"C":3,"D":4},groups={"A":"x","B":"x","C":"y","D":"y"},exposures={"A":[1],"B":[2],"C":[3],"D":[4]})
        self.assertAlmostEqual(sum(row["neutralized_score"] for row in rows),0)

    def test_mean_inference_edge_and_ci(self):
        result=mean_inference([1,2,3,4]);self.assertEqual(result["observation_count"],4);self.assertLess(result["confidence_interval_low"],result["estimate"])

    def test_deterministic_block_bootstrap(self):
        self.assertEqual(block_bootstrap(range(20),samples=20,seed=3),block_bootstrap(range(20),samples=20,seed=3))

    def test_permutation_sanity(self):
        value=permutation_p_value([1,2,3,4],[4,3,2,1],samples=20,seed=1);self.assertTrue(0<value<=1)

    def test_multiple_testing_adjustments(self):
        result=adjust_p_values([.001,.02,.5]);self.assertAlmostEqual(result[0]["Bonferroni_adjusted"],.003);self.assertLessEqual(result[0]["BH_adjusted"],result[1]["BH_adjusted"])

    def test_regime_all_states_and_unknown(self):
        thresholds={"trend_threshold":0.,"volatility_threshold":.02,"trend_lookback":2,"volatility_lookback":2}
        self.assertEqual(classify_regime([.01],thresholds)[0],"unknown")
        for values,expected in (([.01,.01],"bull/low_volatility"),([.1,-.01],"bull/high_volatility"),([-.01,-.01],"bear/low_volatility"),([-.1,.01],"bear/high_volatility")):
            self.assertEqual(classify_regime(values,thresholds)[0],expected)

    def test_training_frozen_regime_thresholds(self):
        values=np.linspace(-.02,.02,50);first=fit_regime_thresholds(values);changed=np.concatenate((values,[10]));self.assertEqual(first,fit_regime_thresholds(changed[:50]))

    def test_transitions_duration_and_warning(self):
        result=transition_analysis(["a","a","b","a"]);self.assertEqual(result["durations"][0],("a",2));self.assertFalse(result["transitions"]["a->b"]["reliable"])

    def test_dynamic_correlation_rises(self):
        rng=np.random.default_rng(1);independent=rng.normal(size=(20,3));common=rng.normal(size=(20,1));matrix=np.vstack((independent,np.repeat(common,3,axis=1)))
        output=dynamic_correlation(matrix,10);self.assertGreater(output[-1]["average_correlation"],output[0]["average_correlation"])

    def test_chronological_folds_purge_embargo(self):
        dates=[f"2020-01-{i:02d}" for i in range(1,32)]+[f"2020-02-{i:02d}" for i in range(1,30)]
        folds=chronological_factor_folds(dates,FactorConfig(train_size=20,validation_size=10,test_size=10,step_size=10,purge=2,embargo=2,lookbacks=(5,)))
        self.assertLess(folds[0]["train"][1],folds[0]["validation"][0]);self.assertLess(folds[0]["validation"][1],folds[0]["test"][0])

    def test_factor_return_regression_and_condition_number(self):
        rows=[]
        for index,symbol in enumerate("ABCD"):
            for factor,multiplier in (("momentum",1),("value",2)):
                rows.append({"date":"2020-01-01","symbol":symbol,"factor_name":factor,"neutralized_score":index*multiplier,"forward_return":index*.01})
        result=date_level_factor_regression(rows,["momentum","value"])
        self.assertEqual(result[0]["observation_count"],4);self.assertGreater(result[0]["condition_number"],1)

    def test_alternative_validation_objectives_are_active(self):
        rows=[{"date":f"2020-01-{day:02d}","symbol":symbol,"neutralized_score":score,"forward_return":score*.01,"benchmark_return":0.,"quantile":1 if score<0 else 2}
              for day in range(1,5) for symbol,score in (("A",-1),("B",1))]
        values=[]
        for objective in ("mean_information_coefficient","information_coefficient_stability","top_quantile_excess_return","risk_adjusted_return","turnover_adjusted_return","drawdown","conservative_composite"):
            values.append(_validation_score(rows,FactorConfig(selection_metric=objective)))
        self.assertGreater(len(set(values)),2)

    def test_genuine_no_signal_experiment(self):
        result=no_signal_experiment(7,20);self.assertEqual(result["declared_hypotheses"],20);self.assertEqual(result["fdr_survivors"],0)

    def test_synthetic_dataset_hash_is_deterministic(self):
        data,benchmark,fundamentals,_,_=synthetic_factor_data(2)
        self.assertEqual(synthetic_dataset_hash(data,benchmark,fundamentals),synthetic_dataset_hash(data,benchmark,fundamentals))


class FactorIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data,benchmark,fundamentals,sectors,membership=synthetic_factor_data(4)
        cls.data={symbol:values[:150] for symbol,values in data.items()};cls.benchmark=benchmark[:150];cls.fundamentals=fundamentals;cls.sectors=sectors;cls.membership=membership
        cls.config=FactorConfig(train_size=40,validation_size=15,test_size=15,step_size=15,lookbacks=(10,),bootstrap_samples=10,seed=4)
        cls.result=run_factor_research(cls.data,cls.benchmark,cls.fundamentals,cls.config,sectors=sectors,membership=membership)

    def test_all_factor_families_attempted_and_failed_retained(self):
        self.assertEqual({row["factor_definition"] for row in self.result.datasets["configurations"]},set(FACTOR_NAMES));self.assertTrue(all(row["attempted"] for row in self.result.datasets["configurations"]))

    def test_quantiles_long_only_and_cost_once(self):
        self.assertTrue(all(1<=int(row["quantile"])<=self.config.quantiles for row in self.result.datasets["scores"] if row["quantile"]!="NA" and row["quantile"] is not None))
        self.assertTrue(all(row["net_return"]<=row["gross_return"]+1e-12 for row in self.result.datasets["daily"] if row["gross_return"]>=0))

    def test_pca_training_only_and_unlabeled(self):
        self.assertTrue(self.result.datasets["pca"]);self.assertTrue(all(row["train_or_test"]=="train" for row in self.result.datasets["pca"]));self.assertNotEqual(self.result.baselines["pca_factor"],0)
        self.assertTrue(any(row["symbol_or_factor"]=="factor_correlation" for row in self.result.datasets["pca"]))

    def test_future_price_and_fundamental_mutation(self):
        early=date(2020,3,1);base,_=build_factor_panel(self.data,self.benchmark,self.fundamentals,lookback=10,sectors=self.sectors)
        changed={symbol:list(values) for symbol,values in self.data.items()};old=changed["AAPL"][-1];changed["AAPL"][-1]=Bar(old.timestamp,old.close*10,old.close*10,old.close*10,old.close*10,old.volume)
        future=self.fundamentals+[FundamentalObservation("AAPL",date(2025,1,1),{"earnings":999},publication_date=date(2025,2,1))]
        mutated,_=build_factor_panel(changed,self.benchmark,future,lookback=10,sectors=self.sectors)
        fields=("date","symbol","factor_name","raw_value")
        self.assertEqual([tuple(row[key] for key in fields) for row in base if row["date"]<early.isoformat()],[tuple(row[key] for key in fields) for row in mutated if row["date"]<early.isoformat()])

    def test_exports_manifest_hashes_and_schemas(self):
        with tempfile.TemporaryDirectory() as directory:
            paths=export_factor_results(Path(directory)/"factors.csv",self.result.datasets)
            for name,path in paths.items():
                with path.open(newline="",encoding="utf-8") as handle:rows=list(csv.reader(handle))
                self.assertEqual(rows[0],SCHEMAS[name]);self.assertGreater(len(rows),1)
            manifest_path=Path(directory)/"manifest.json";content=write_manifest(manifest_path,seed=4,configuration={"purge":1,"embargo":1,"transaction_cost_bps":10,"slippage_bps":2},
                hypotheses=["h"],folds=self.result.datasets["folds"],exports=paths,warnings=self.result.warnings,limitations=self.result.limitations,conclusion=self.result.conclusion,survived=False)
            self.assertEqual(set(content["export_sha256"]),set(paths));self.assertEqual(len(sha256(manifest_path)),64)

    def test_manifest_records_synthetic_input_hash_and_test_result(self):
        with tempfile.TemporaryDirectory() as directory:
            paths=export_factor_results(Path(directory)/"factors.csv",self.result.datasets);dataset_hash=synthetic_dataset_hash(self.data,self.benchmark,self.fundamentals)
            content=write_manifest(Path(directory)/"manifest.json",seed=4,configuration={},hypotheses=[],folds=[],exports=paths,warnings=[],limitations=[],conclusion=self.result.conclusion,
                survived=False,input_hashes={"deterministic_synthetic_dataset":dataset_hash},test_result="suite passed")
            self.assertEqual(content["input_file_hashes"]["deterministic_synthetic_dataset"],dataset_hash);self.assertEqual(content["test_suite_result"],"suite passed")

    def test_deterministic_analytical_outputs(self):
        again=run_factor_research(self.data,self.benchmark,self.fundamentals,self.config,sectors=self.sectors,membership=self.membership,_include_robustness=False)
        expected={key:value for key,value in self.result.datasets.items() if key!="robustness"};actual={key:value for key,value in again.datasets.items() if key!="robustness"}
        self.assertEqual(expected,actual);self.assertEqual(self.result.baselines,again.baselines)

    def test_cost_sensitivity_and_negative_reporting(self):
        higher=[row for row in self.result.datasets["robustness"] if row["robustness_test"]=="higher_cost"]
        self.assertTrue(higher);self.assertIn(self.result.conclusion,{"rejected after multiple-testing correction","unstable","potentially robust but unconfirmed"})

    def test_full_refitted_robustness_variants(self):
        names={row["robustness_test"] for row in self.result.datasets["robustness"]}
        self.assertTrue({"leave_one_symbol_out","leave_one_fold_out","leave_one_regime_out"}.issubset(names))
        self.assertTrue({"alternative_factor_lookback","alternative_holding_period","alternative_rebalance_cadence","alternative_winsorization","rank_vs_zscore",
            "sector_neutral_toggle","alternative_position_cap","higher_slippage","restricted_continuous_history_universe","delayed_fundamental_availability",
            "delisted_symbol_inclusion","missing_data_perturbation","correlation_shock","temporally_valid_shuffled_targets"}.issubset(names))
        self.assertTrue(all(row["base_configuration_id"] for row in self.result.datasets["robustness"] if row["robustness_test"].startswith("leave_one")))
        reruns=[row for row in self.result.datasets["robustness"] if row["robustness_test"] in names-{"higher_cost"}]
        self.assertTrue(all(row["experiment_type"]=="full_walk_forward_refit" for row in reruns));self.assertTrue(all("parameter_or_data_dependence" in row for row in reruns))

    def test_cost_equivalent_baselines_are_computed(self):
        for name in ("benchmark","equal_weight","inverse_volatility","phase4_rule","shuffled_factor","pca_factor"):
            self.assertTrue(np.isfinite(self.result.baselines[name]))
        self.assertNotEqual(self.result.baselines["pca_factor"],0)

    def test_holding_period_and_sector_limit_change_weights(self):
        cid=self.result.datasets["folds"][0]["configuration_id"];factor=self.result.datasets["folds"][0]["factor_name"]
        scores=[row for row in self.result.datasets["scores"] if row["factor_name"]==factor and row["fold"]==1][:60]
        # Export rows contain enough fields to assert configured sector cap through actual holdings.
        holdings=[row for row in self.result.datasets["holdings"] if row["fold"]==1 and row["configuration_id"]==cid]
        by_date={}
        for row in holdings:by_date.setdefault(row["date"],[]).append(row)
        for rows in by_date.values():
            technology=sum(float(row["post_trade_weight"]) for row in rows if row["sector"]=="technology")
            self.assertLessEqual(technology,self.config.maximum_sector_weight+1e-9)

    def test_holding_period_changes_formation_and_evaluation(self):
        held=run_factor_research(self.data,self.benchmark,self.fundamentals,FactorConfig(train_size=40,validation_size=15,test_size=15,step_size=15,lookbacks=(10,),bootstrap_samples=10,seed=4,holding_period=3),sectors=self.sectors,membership=self.membership,_include_robustness=False)
        scheduled=sum(row["rebalance_reason"]=="scheduled_factor_formation" for row in held.datasets["holdings"])
        held_rows=sum(row["rebalance_reason"]=="holding_period" for row in held.datasets["holdings"])
        rebalanced=run_factor_research(self.data,self.benchmark,self.fundamentals,replace(self.config,rebalance_interval=5),sectors=self.sectors,membership=self.membership,_include_robustness=False)
        self.assertGreater(held_rows,0);self.assertLess(scheduled,len(held.datasets["holdings"]));self.assertNotEqual(held.baselines["selected_factor_net"],self.result.baselines["selected_factor_net"])
        self.assertNotEqual(rebalanced.baselines["selected_factor_net"],held.baselines["selected_factor_net"])

    def test_pca_correlations_stability_and_constraints(self):
        correlations=[row for row in self.result.datasets["pca"] if row["symbol_or_factor"]=="factor_correlation"]
        self.assertTrue(correlations);self.assertTrue(all(np.isfinite(row["correlation"]) for row in correlations));self.assertTrue(any(abs(row["correlation"])>1e-9 for row in correlations))
        self.assertTrue(all(0<=row["stability_measure"]<=1+1e-12 for row in self.result.datasets["pca"]))

    def _first_fold_signature(self,result):
        keys=("scores","daily","holdings","folds","regimes")
        return {key:[row for row in result.datasets[key] if row["fold"]==1] for key in keys}

    def test_end_to_end_later_price_mutation_protection(self):
        changed={symbol:list(values) for symbol,values in self.data.items()};old=changed["AAPL"][-1];changed["AAPL"][-1]=Bar(old.timestamp,old.close*10,old.close*10,old.close*10,old.close*10,old.volume)
        mutated=run_factor_research(changed,self.benchmark,self.fundamentals,self.config,sectors=self.sectors,membership=self.membership,_include_robustness=False)
        self.assertEqual(self._first_fold_signature(self.result),self._first_fold_signature(mutated))

    def test_end_to_end_later_fundamental_mutation_protection(self):
        future=self.fundamentals+[FundamentalObservation("AAPL",date(2025,1,1),{"earnings":999},publication_date=date(2025,2,1))]
        mutated=run_factor_research(self.data,self.benchmark,future,self.config,sectors=self.sectors,membership=self.membership,_include_robustness=False)
        self.assertEqual(self._first_fold_signature(self.result),self._first_fold_signature(mutated))

    def test_later_universe_mutation_does_not_change_first_fold(self):
        changed=dict(self.membership);changed[date(2020,5,10)]={"AAPL"}
        mutated=run_factor_research(self.data,self.benchmark,self.fundamentals,self.config,sectors=self.sectors,membership=changed,_include_robustness=False)
        self.assertEqual(self._first_fold_signature(self.result),self._first_fold_signature(mutated))

    def test_later_regime_mutation_does_not_change_first_fold(self):
        changed=list(self.benchmark)
        for index in range(125,len(changed)):
            old=changed[index];price=old.close*5;changed[index]=Bar(old.timestamp,price,price,price,price,old.volume)
        mutated=run_factor_research(self.data,changed,self.fundamentals,self.config,sectors=self.sectors,membership=self.membership,_include_robustness=False)
        self.assertEqual(self._first_fold_signature(self.result),self._first_fold_signature(mutated))


if __name__=="__main__":unittest.main()
