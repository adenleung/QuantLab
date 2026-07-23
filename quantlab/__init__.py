"""QuantLab educational market simulator."""

from .broker import Broker, BrokerConfig
from .data import Bar, load_csv, synthetic_bars, validate_bars
from .engine import BacktestEngine, BacktestResult
from .laboratory import LaboratoryResult, StrategyCandidate, export_laboratory_results, walk_forward_test
from .ml_research import MLConfig, MLResearchResult, build_ml_dataset, run_ml_research
from .allocation import allocate, risk_contributions, volatility_target
from .portfolio import PortfolioConfig, PortfolioResult, run_portfolio_research
from .factor_research import FactorConfig,FactorResearchResult,run_factor_research
from .providers import AlphaVantageProvider, MarketDataError, TwelveDataProvider, download_daily_bars
from .research import (
    ResearchResult,
    align_series,
    compute_correlation,
    compute_returns,
    detect_anomalies,
    detect_regimes,
    export_research_results,
    monte_carlo_simulation,
    research_cli,
    rolling_stats,
    run_cross_sectional_research,
)

__all__ = [
    "AlphaVantageProvider",
    "BacktestEngine",
    "BacktestResult",
    "Bar",
    "Broker",
    "BrokerConfig",
    "MarketDataError",
    "MLConfig",
    "MLResearchResult",
    "FactorConfig",
    "FactorResearchResult",
    "LaboratoryResult",
    "ResearchResult",
    "PortfolioConfig",
    "PortfolioResult",
    "TwelveDataProvider",
    "StrategyCandidate",
    "align_series",
    "allocate",
    "compute_correlation",
    "compute_returns",
    "build_ml_dataset",
    "detect_anomalies",
    "detect_regimes",
    "download_daily_bars",
    "export_research_results",
    "export_laboratory_results",
    "load_csv",
    "monte_carlo_simulation",
    "research_cli",
    "rolling_stats",
    "risk_contributions",
    "run_cross_sectional_research",
    "run_ml_research",
    "run_factor_research",
    "synthetic_bars",
    "validate_bars",
    "volatility_target",
    "walk_forward_test",
    "run_portfolio_research",
]
