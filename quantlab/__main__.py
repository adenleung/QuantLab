from __future__ import annotations

import argparse
import os
from dataclasses import asdict,replace
from pathlib import Path

from .broker import Broker, BrokerConfig
from .data import load_csv, synthetic_bars
from .engine import BacktestEngine
from .laboratory import export_laboratory_results, walk_forward_test
from .ml_research import ml_research_cli
from .allocation import allocate
from .portfolio import METHODS, PortfolioConfig, export_portfolio_results, performance_summary, portfolio_cli_data, run_portfolio_research
from .stress import stress_test
from .factor_exports import export_factor_results
from .factor_research import FactorConfig,run_factor_research,synthetic_dataset_hash,synthetic_factor_data
from .factors import FACTOR_NAMES
from .research_manifest import write_manifest
from .providers import AlphaVantageProvider, TwelveDataProvider, download_daily_bars
from .research import describe_research_methods, research_cli
from .strategy import BuyAndHold, MovingAverageCross
from .paper_trading import (DataMode,OrderSide,OrderType,PaperConfig,PaperStore,PaperTradingEngine,SimulationClock,
                            deterministic_synthetic_events,export_paper_run)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the QuantLab Phase 2 simulator")
    parser.add_argument("--csv")
    parser.add_argument("--strategy", choices=("hold", "sma"), default="sma")
    parser.add_argument("--days", type=int, default=500)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--cash", type=float, default=100_000)
    parser.add_argument("--symbols", nargs="*", default=["AAPL"])
    parser.add_argument("--benchmark", default="SPY")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--research", action="store_true")
    parser.add_argument("--output-csv")
    parser.add_argument("--laboratory", action="store_true")
    parser.add_argument("--ml-research", action="store_true")
    parser.add_argument("--ml-output")
    parser.add_argument("--ml-task", choices=("regression", "classification", "ranking"), default="regression")
    parser.add_argument("--portfolio-research", action="store_true")
    parser.add_argument("--portfolio-method", choices=("compare",) + METHODS, default="compare")
    parser.add_argument("--portfolio-output")
    parser.add_argument("--factor-research", action="store_true")
    parser.add_argument("--factor-method", choices=("compare",)+FACTOR_NAMES, default="compare")
    parser.add_argument("--factor-output")
    parser.add_argument("--factor-holding-period", type=int, default=1)
    parser.add_argument("--factor-quantiles", type=int, default=3)
    parser.add_argument("--factor-cost-bps", type=float, default=10.0)
    parser.add_argument("--factor-slippage-bps", type=float, default=2.0)
    parser.add_argument("--factor-winsorization", type=float, default=.05)
    parser.add_argument("--factor-sector-neutral", action="store_true")
    parser.add_argument("--factor-purge", type=int, default=1)
    parser.add_argument("--factor-embargo", type=int, default=1)
    parser.add_argument("--factor-bootstrap-samples", type=int, default=100)
    parser.add_argument("--factor-lookbacks", nargs="+", type=int, default=[10,20])
    parser.add_argument("--factor-selection-metric", choices=("mean_information_coefficient","information_coefficient_stability","top_quantile_excess_return","risk_adjusted_return","turnover_adjusted_return","drawdown","conservative_composite"), default="mean_information_coefficient")
    parser.add_argument("--factor-maximum-sector-weight", type=float, default=.6)
    parser.add_argument("--factor-test-result", default="not run by CLI")
    parser.add_argument("--paper-trading", action="store_true")
    parser.add_argument("--paper-action", choices=("replay","pause","resume","status","reconcile","export"), default="replay")
    parser.add_argument("--paper-db", default="phase8-paper.sqlite")
    parser.add_argument("--paper-output", default="phase8-exports")
    parser.add_argument("--paper-days", type=int, default=120)
    parser.add_argument("--paper-no-cost-diagnostic", action="store_true")
    args = parser.parse_args()

    if args.paper_trading:
        symbols=tuple(args.symbols or ["AAPL"]);events=deterministic_synthetic_events(symbols,args.paper_days,args.seed);clock=SimulationClock(events);store=PaperStore(args.paper_db)
        paper_config=PaperConfig(spread_bps=0,slippage_bps=0,transaction_cost_bps=0) if args.paper_no_cost_diagnostic else PaperConfig()
        engine=PaperTradingEngine(clock,store,paper_config,sectors={symbol:"unknown" for symbol in symbols},benchmark_symbol=args.benchmark if args.benchmark in symbols else None,run_id=f"phase8-seed-{args.seed}")
        if args.paper_action=="replay":
            clock.start();first=engine.process_next()
            if first:engine.submit_intent("deterministic-buy-1",first.symbol,OrderSide.BUY,10,OrderType.MARKET,clock.now)
            while clock.state.value=="running":engine.process_next()
            paths=export_paper_run(engine,args.paper_output);print("QuantLab Phase 8 SIMULATION ONLY deterministic replay");print(f"NAV: {engine.nav():.2f}; fills: {len(engine.fills)}; orders: {len(engine.orders)}");print(f"Manifest: {paths['run_manifest']}")
        else:
            engine.restore()
            if args.paper_action=="pause":clock.pause();engine.save_checkpoint()
            elif args.paper_action=="resume":clock.resume();engine.save_checkpoint()
            elif args.paper_action=="reconcile":print(engine.reconcile())
            elif args.paper_action=="export":print(export_paper_run(engine,args.paper_output)["run_manifest"])
            else:print(engine.state())
        store.close();return

    if args.factor_research:
        factor_data,factor_benchmark,fundamentals,sectors,membership=synthetic_factor_data(args.seed)
        chosen_factors=FACTOR_NAMES if args.factor_method=="compare" else (args.factor_method,)
        factor_config=FactorConfig(seed=args.seed,bootstrap_seed=args.seed,holding_period=args.factor_holding_period,quantiles=args.factor_quantiles,
                                   transaction_cost_bps=args.factor_cost_bps,slippage_bps=args.factor_slippage_bps,winsorization=args.factor_winsorization,
                                   sector_neutral=args.factor_sector_neutral,purge=args.factor_purge,embargo=args.factor_embargo,bootstrap_samples=args.factor_bootstrap_samples,
                                   lookbacks=tuple(args.factor_lookbacks),factor_names=tuple(chosen_factors),selection_metric=args.factor_selection_metric,
                                   maximum_sector_weight=args.factor_maximum_sector_weight)
        factor_result=run_factor_research(factor_data,factor_benchmark,fundamentals,factor_config,sectors=sectors,membership=membership)
        print("QuantLab Phase 7 point-in-time factor and regime research")
        print(f"Attempted hypotheses: {factor_result.diagnostics['hypotheses']}; raw significant: {factor_result.diagnostics['raw_significant']}; FDR survivors: {factor_result.diagnostics['adjusted_survivors']}")
        for name,value in factor_result.baselines.items():print(f"  {name:24s} {value:8.2%}")
        for fold in factor_result.datasets["folds"]:
            if fold["selected"]:print(f"  Fold {fold['fold']}: {fold['factor_name']} validation IC={fold['validation_score']:.3f}, test IC={fold['test_information_coefficient']:.3f}, gross/net={fold['gross_return']:.2%}/{fold['net_return']:.2%}")
        print(f"Conclusion: {factor_result.conclusion}")
        print(f"Independent no-signal experiment: {factor_result.diagnostics['no_signal_experiment']}")
        for warning in factor_result.warnings:print(f"Warning: {warning}")
        if args.factor_output:
            export_paths=export_factor_results(args.factor_output,factor_result.datasets)
            manifest_path=Path(args.factor_output).with_name(Path(args.factor_output).stem+"-manifest.json")
            manifest=write_manifest(manifest_path,seed=args.seed,configuration=asdict(factor_config),
                                    hypotheses=[row["configuration_id"] for row in factor_result.datasets["configurations"]],
                                    folds=factor_result.datasets["folds"],exports=export_paths,warnings=factor_result.warnings,
                                    limitations=factor_result.limitations,conclusion=factor_result.conclusion,
                                    survived=bool(factor_result.diagnostics["adjusted_survivors"]),
                                    input_hashes={"deterministic_synthetic_dataset":synthetic_dataset_hash(factor_data,factor_benchmark,fundamentals)},
                                    test_result=args.factor_test_result)
            for name,path in export_paths.items():print(f"{name.title()} CSV: {path}")
            print(f"Manifest JSON: {manifest_path}")
        return

    if args.portfolio_research:
        portfolio_data, portfolio_benchmark, caps, sectors, clusters = portfolio_cli_data(args.seed)
        methods = METHODS if args.portfolio_method == "compare" else (args.portfolio_method,)
        result = run_portfolio_research(portfolio_data, portfolio_benchmark, PortfolioConfig(), methods=methods,
                                        market_caps=caps, sectors=sectors, clusters=clusters)
        equal = allocate("equal_weight", [[.01, .005, -.002, .003], [.002, -.004, .006, .001]], list(portfolio_data),
                         max_weight=.5, min_cash=.05)
        result = replace(result, stress=stress_test(equal, sectors))
        print("QuantLab Phase 6 leakage-safe portfolio research")
        print("Offline, long-only, unlevered simulation; scenario results are estimates, not forecasts")
        for fold in result.folds:
            print(f"  Fold {fold['fold']}: selected {fold['selected_method']}; gross={fold['gross_return']:.2%} "
                  f"net={fold['net_return']:.2%} benchmark={fold['benchmark_return']:.2%}")
        print("Allocation comparison (mean fold gross / net / benchmark):")
        for method in methods:
            rows = [row for row in result.comparisons if row["allocation_method"] == method]
            gross = sum(row["gross_return"] for row in rows) / len(rows)
            net = sum(row["cumulative_return"] for row in rows) / len(rows)
            benchmark_mean = sum(row["benchmark_return"] for row in rows) / len(rows)
            print(f"  {method:20s} {gross:8.2%} / {net:8.2%} / {benchmark_mean:8.2%}")
        selected = performance_summary(result.daily)
        print(f"Selected combined gross/net: {selected['gross_return']:.2%} / {selected['cumulative_return']:.2%}")
        print(f"Benchmark: {selected['benchmark_return']:.2%}; costs: {selected['transaction_cost_impact']:.2%}")
        print(f"Regime results: {result.diagnostics['performance_by_regime']}")
        print(f"Return contribution by symbol: {result.diagnostics['return_contribution_by_symbol']}")
        print("Diversification/risk controls improved unseen results only if the comparisons above exceed equal weight and benchmark.")
        if args.portfolio_output:
            paths = export_portfolio_results(args.portfolio_output, result)
            for name, path in paths.items(): print(f"{name.title()} CSV: {path}")
        return

    if args.ml_research:
        result = ml_research_cli(args.seed, args.ml_output, args.ml_task)
        print("QuantLab Phase 5 leakage-safe ML research")
        print(f"Task: {args.ml_task}; folds: {len(result.fold_summaries)}")
        print(f"Out-of-sample gross return: {result.aggregate_metrics['gross_return']:.2%}")
        print(f"Out-of-sample net return:   {result.aggregate_metrics['net_return']:.2%}")
        print(f"Buy-and-hold benchmark:     {result.aggregate_metrics['benchmark_return']:.2%}")
        print(f"Excess versus benchmark:    {result.aggregate_metrics['excess_vs_benchmark']:.2%}")
        print(f"Phase 4 momentum baseline:  {result.aggregate_metrics['phase4_momentum_return']:.2%}")
        print(f"Phase 4 reversion baseline: {result.aggregate_metrics['phase4_mean_reversion_return']:.2%}")
        print(f"Turnover / cost: {result.aggregate_metrics['turnover']:.0f} / {result.aggregate_metrics['transaction_cost']:.2%}")
        for warning in result.warnings:
            print(f"Warning: {warning}")
        if args.ml_output:
            print(f"Predictions CSV: {args.ml_output}")
        return

    if args.laboratory:
        bars = synthetic_bars(args.days, args.seed)
        result = walk_forward_test(bars, train_size=max(60, args.days // 2),
                                   test_size=max(10, args.days // 10), transaction_cost_bps=10.0)
        print("QuantLab Phase 4 leakage-safe strategy laboratory")
        print("Rule-based, offline, simulated walk-forward evaluation")
        for index, fold in enumerate(result.folds, 1):
            print(f"  Fold {index}: train {fold.train_start}..{fold.train_end}; test {fold.test_start}..{fold.test_end}; "
                  f"{fold.candidate.name} net={fold.test_return:.2%} gross={fold.gross_test_return:.2%}")
        print(f"Out-of-sample net return:   {result.metrics['out_of_sample_return']:.2%}")
        print(f"Out-of-sample gross return: {result.metrics['gross_out_of_sample_return']:.2%}")
        print(f"Buy-and-hold benchmark:     {result.metrics['benchmark_out_of_sample_return']:.2%}")
        print(f"Excess versus benchmark:    {result.metrics['excess_return_vs_benchmark']:.2%}")
        print(f"Transaction-cost impact:    {result.metrics['total_transaction_cost']:.2%}")
        if args.output_csv:
            export_laboratory_results(args.output_csv, result)
            print(f"Walk-forward CSV: {args.output_csv}")
        return

    if args.research:
        result = research_cli(symbols=args.symbols, output_csv=args.output_csv)
        print("QuantLab Phase 3 research")
        print(describe_research_methods())
        print("Latest cross-sectional ranking (1 = strongest; volatility 1 = lowest):")
        latest_date = result.feature_table[-1]["date"] if result.feature_table else None
        latest = [row for row in result.feature_table if row["date"] == latest_date]
        print(f"  {'Symbol':8s} {'Momentum':>10s} {'Avg return':>12s} {'Volatility':>12s} {'Ranks M/A/V':>14s}")
        for row in sorted(latest, key=lambda item: item["momentum_rank"]):
            ranks = f"{row['momentum_rank']}/{row['average_return_rank']}/{row['volatility_rank']}"
            print(f"  {row['symbol']:8s} {row['momentum']:10.2%} {row['average_return']:12.2%} {row['volatility']:12.2%} {ranks:>14s}")
        print("Risk analytics:")
        print(f"  {'Symbol':8s} {'Ann return':>11s} {'Ann vol':>10s} {'Sharpe':>8s} {'Sortino':>8s} {'Max DD':>9s}")
        for symbol, metrics in result.analytics.items():
            print(f"  {symbol:8s} {metrics['annualized_return']:11.2%} {metrics['annualized_volatility']:10.2%} "
                  f"{metrics['sharpe']:8.2f} {metrics['sortino']:8.2f} {metrics['maximum_drawdown']:9.2%}")
        if result.regimes:
            print("Regimes:")
            for regime in result.regimes:
                print(f"  {regime['date']}: {regime['regime']}")
        if result.anomalies:
            print(f"Anomalies detected: {len(result.anomalies)}")
        if args.output_csv:
            print(f"Feature table CSV: {args.output_csv}")
        return

    if args.csv:
        bars = load_csv(args.csv)
    elif args.offline:
        bars = synthetic_bars(args.days, args.seed)
    else:
        root = Path(__file__).resolve().parent.parent
        env_path = root / ".env"
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                if line.startswith("TWELVEDATA_API_KEY="):
                    os.environ.setdefault("TWELVEDATA_API_KEY", line.split("=", 1)[1])
                if line.startswith("ALPHAVANTAGE_API_KEY="):
                    os.environ.setdefault("ALPHAVANTAGE_API_KEY", line.split("=", 1)[1])

        primary = TwelveDataProvider(api_key=os.getenv("TWELVEDATA_API_KEY"), cache_dir=root / ".cache" / "market-data")
        fallback = AlphaVantageProvider(api_key=os.getenv("ALPHAVANTAGE_API_KEY"), cache_dir=root / ".cache" / "market-data")
        data = download_daily_bars(args.symbols + [args.benchmark], primary_provider=primary, fallback_provider=fallback, cache_dir=root / ".cache" / "market-data")
        bars = data.get(args.symbols[0], [])
        if not bars:
            bars = synthetic_bars(args.days, args.seed)

    strategy = BuyAndHold(100) if args.strategy == "hold" else MovingAverageCross(20, 50, 100)
    result = BacktestEngine(bars, strategy, Broker(BrokerConfig(initial_cash=args.cash))).run()
    print("QuantLab Phase 2 result")
    for name, value in result.metrics.items():
        print(f"{name:24s} {value: .2%}" if name != "sharpe_ratio" else f"{name:24s} {value: .3f}")
    print(f"{'trades':24s} {result.trade_count}")
    print(f"{'rejected orders':24s} {result.rejected_order_count}")
    print(f"{'final equity':24s} ${result.equity[-1]:,.2f}")


if __name__ == "__main__":
    main()
