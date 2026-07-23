# QuantLab — Phase 2 Market Simulator

An educational, event-driven paper-trading and backtesting environment. Phase 2
extends the verified Phase 1 simulator with a provider-based market-data layer,
offline fallbacks, multiple-symbol support, and benchmark-aware workflows.

## Included

- OHLCV market bars with strict validation
- Synthetic data generator and CSV loader
- Provider-based daily data architecture with Twelve Data and Alpha Vantage
- Clean placeholders for Finazon and Alpaca market-data providers
- Local caching for previously downloaded data
- Multi-symbol support with a benchmark such as SPY
- Adjusted-price handling where available
- Offline fallbacks that preserve synthetic data and CSV loading
- Deterministic unit tests with mocked API responses

This project is simulation software, not financial advice. It deliberately has
no live brokerage connection and cannot place real trades.

## Phase 4 strategy laboratory

Phase 4 adds deterministic momentum, mean-reversion, and moving-average rules.
Walk-forward evaluation selects parameters on chronological training windows and
then freezes them for the following unseen test window. Signals use completed
bars only, transaction costs are deducted from every position change, and net
out-of-sample performance is compared with both gross performance and a
buy-and-hold benchmark. It contains no machine learning or reinforcement learning.

```powershell
python -m quantlab --laboratory --offline --days 300 --seed 7 --output-csv phase4-walk-forward.csv
```

## Phase 5 machine-learning research

Phase 5 evaluates regression, direction-classification, and cross-sectional
ranking targets with purged chronological train/validation/test folds. All
features are lagged, preprocessing and optional PCA are fitted on training data,
and model choices are frozen before unseen test evaluation. The implementation
uses inspectable deterministic NumPy baselines and exports predictions, fold
summaries, and the complete model-selection audit.

```powershell
python -m quantlab --ml-research --offline --seed 7 --ml-output phase5-predictions.csv
```

This is research-only software. Predictions create simulated positions for
evaluation; they cannot submit orders or connect to a brokerage.

## Phase 6 portfolio research

Phase 6 asks whether diversification and risk controls improve results on unseen
periods. It compares these long-only, unlevered allocations:

- **Equal weight:** splits risky capital evenly. It is simple and is the primary
  portfolio baseline.
- **Market-cap weight:** allocates in proportion to supplied point-in-time market
  capitalizations.
- **Inverse volatility:** gives historically quieter assets larger weights.
- **Minimum variance:** uses a regularized covariance matrix to seek low estimated
  portfolio variance under long-only constraints.
- **Risk parity:** iteratively approximates equal contribution to estimated risk.
- **Signal weighted:** weights positive Phase 4-style momentum signals; Phase 5
  predictions are not used by default.
- **Cash:** holds simulated cash as a zero-return baseline.

Covariance measures how asset returns moved together historically. It is noisy,
especially with short samples, so QuantLab shrinks off-diagonal estimates and
falls back safely if optimization is unstable. Risk contribution decomposes
estimated portfolio volatility among assets; it is not a causal claim and may
change abruptly. Diversification that appeared reliable historically can fail
during crises when correlations approach one.

Volatility targeting reduces risky exposure when trailing estimated volatility
exceeds the target. It never borrows or introduces leverage; unused allocation
remains in cash. Walk-forward evaluation chooses an allocation method using
training and validation periods, freezes the choice, and evaluates the following
unseen test period after simulated turnover, slippage, and costs.

```powershell
.\.venv\Scripts\Activate.ps1
python -m quantlab --portfolio-research --offline --seed 7 `
  --portfolio-method compare --portfolio-output phase6-portfolio.csv
python -m unittest discover -s tests -v
```

Look-ahead bias, survivorship bias, covariance estimation error, and repeated
model or allocation comparisons can materially overstate results. Synthetic
examples do not reproduce real liquidity, taxes, corporate actions, or market
impact. All results and stress scenarios are educational estimates—not forecasts
or financial advice. QuantLab cannot submit orders or connect to a brokerage.

## Phase 7 advanced factor and regime research

**Project status: Phases 1–9 complete; Phase 10 has not begun.**

Phase 7 is complete as an offline synthetic-data research phase. It is not a production-trading system and adds no live-data, brokerage, leverage, short-selling, derivatives, autonomous-trading, or real-money capability.

## Phase 8 deterministic paper-trading simulation

Phase 8 is a **SIMULATION ONLY** event-driven environment with historical, synthetic, and delayed read-only data envelopes; event-time/available-time leakage controls; session and data-quality handling; market and limit order state machines; deterministic partial fills and costs; portfolio accounting and risk controls; SQLite persistence, checkpoints, idempotency, reconciliation, and versioned exports. It contains no executable-order transport or brokerage authentication. See `PHASE8_COMPLETION_REPORT.md`.

A **factor score** ranks an asset using information known at a formation date; a
**factor return** is the later outcome of a portfolio formed from those frozen
scores. QuantLab implements momentum (past compounded return), reversal (recent
weakness), value (fundamental yield), quality (profitability and balance-sheet
attributes), size (negative log market capitalization), low volatility, liquidity,
and simple equal-weight composites. Top-quantile portfolios are long-only;
top-minus-bottom results are hypothetical diagnostics and never executable shorts.

Fundamentals retain fiscal-period, publication, and availability dates. A report
cannot affect a score before it was available. Reporting lag, changing index
membership, exclusions, and a disappearing synthetic company are recorded to
expose look-ahead, universe-selection, and survivorship risks. Real datasets without
historical constituents still cannot fully correct survivorship bias.

Cross-sectional winsorization, ranks, z-scores, robust median/MAD scaling, sector
neutralization, and multivariate residualization are calculated separately by
formation date. Neutralization removes measured exposures; it does not make a
portfolio risk-free. PCA is fitted on training returns only and remains unlabeled:
explained variance is not economic meaning or predictive evidence.

Rule regimes use trailing benchmark trend and volatility with training-frozen
thresholds. Transition probabilities may be unstable and are flagged when counts
are sparse. Information coefficients measure cross-sectional score/outcome
association. Confidence intervals, block bootstrap resampling, permutation tests,
and effect sizes describe uncertainty, but statistical significance is neither
causality nor a trading guarantee. Bonferroni, Holm, and Benjamini–Hochberg controls
address multiple testing; data snooping can still make historical factors appear
strong. Turnover and costs commonly erase weak effects, and diversification can
fail when correlations converge during crises.

```powershell
.\.venv\Scripts\Activate.ps1
python -m quantlab --factor-research --offline --seed 7 `
  --factor-method compare --factor-lookbacks 10 20 `
  --factor-output phase7-factors.csv
python -m unittest discover -s tests -v
```

Phase 7 writes deterministic analytical CSVs for scores, daily portfolios,
holdings, fold summaries, regimes, statistical tests, attempted configurations,
robustness checks, and PCA comparisons. Their schemas are defined in
`quantlab/factor_exports.py`; missing fields use `NA`, failed configurations remain
visible, and rows use deterministic ordering. The companion manifest records the
runtime, seed, complete hypothesis family, fold boundaries, costs, warnings,
limitations, export filenames, and SHA-256 hashes. Reproduce a run with the same
seed and arguments and compare the CSV hashes; the manifest timestamp itself may
differ.

Phase 7 uses synthetic fundamentals and simplified liquidity/capacity estimates.
It omits taxes, corporate actions, complete delisting returns, real filing feeds,
market impact, and proof of executable capacity. Negative or insignificant results
are valid research outcomes. This software remains educational, offline-compatible,
simulation-only, and not financial advice.

## Windows PowerShell quick start

Python 3.11+ is recommended. Run these commands from the project directory:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
python -m quantlab --strategy sma --days 200 --seed 7 --offline
python -m unittest discover -s tests -v
```

If you want to try the online-style providers, copy the sample environment file
and add your own keys:

```powershell
Copy-Item .env.example .env
notepad .env
```

Then run:

```powershell
python -m quantlab --symbols AAPL MSFT --benchmark SPY
```

## Offline example

To test historical daily data from a local CSV with columns
`timestamp,open,high,low,close,volume`:

```powershell
python -m quantlab --csv data/example.csv --strategy sma
```

## Phase 2 architecture

1. `data.py` validates input and creates reproducible synthetic prices.
2. `providers.py` fetches daily OHLCV bars from providers, caches them locally,
and validates the content.
3. `strategy.py` observes completed bars and submits target orders.
4. `engine.py` queues those orders and fills them at the next bar's open.
5. `broker.py` applies costs, risk limits, and portfolio accounting.
6. `metrics.py` evaluates the resulting equity curve.

## Notes and limitations

- Live provider access requires real API keys and network access.
- This build remains educational and simulation-only; it does not submit real
  orders or connect to a brokerage.
- Finazon and Alpaca market-data integrations are intentionally left as clean
  placeholders for future expansion.
