# Phase 9 Dashboard Data Contract

Dashboard schema is `quantlab.dashboard.v1`. Calculations retain source precision and round only for display. Cost-inclusive/net is the default; no-cost is always diagnostic-only.

| Display | Source / fields | Formula and location | Unit / window / observations | Precision and classification | Missing, replay and filter behavior |
|---|---|---|---|---|---|
| Paper NAV | Phase 8 manifest `reconciliation.nav` | Direct, server | USD / full replay / final snapshot | 2–5 decimals, net | Unavailable; replay uses bounded snapshot; run/date filters |
| Net cumulative return | manifest NAV and `initial_cash` | `nav / initial_cash - 1`, server | % / full replay / 86 cycles | 4 decimals, net | Unavailable; matched run/replay/date |
| Benchmark return | `performance.csv.benchmark_return` | Final non-missing value, server | % / matched replay | 5 decimals, net-equivalent accepted baseline | Unavailable; date/replay/run |
| Active return | portfolio and benchmark | portfolio return minus benchmark, server | percentage points / matched period | 4 decimals, net | Unavailable or unequal-horizon warning |
| Sharpe | `performance.csv.daily_return` | mean / sample SD × √252, dashboard view | annualized / selected period / ≥2 nonconstant observations | 2 decimals, net | Insufficient history; date/replay/run |
| Drawdown | `portfolio_snapshots.csv.nav` | `nav / running_max(nav) - 1`, view | % / selected period | 2 decimals, net | Unavailable; date/replay/run |
| Costs, cash and P&L | snapshots and manifest | Direct fields | USD / timestamped | 2–6 decimals, net | Unavailable; date/replay/run |
| Positions | `positions.csv` | Direct fields | position snapshot rows | source precision, simulated | Empty/unavailable when temporal field required but absent; symbol filter |
| Risk limits | `risk_limit_usage.csv`, manifest configuration | Direct observation and limit utilization | ratio / per event | 2 decimals | Unavailable field; date/replay/run |
| Factor evidence | Phase 7 statistics, folds and daily | Direct IC, return and p-value fields | accepted walk-forward windows | source/display precision, gross/net explicitly labeled | Unavailable; factor/strategy/regime/date/replay |
| FDR result | statistics `rejected_adjusted` | true count / 24, server | declared family | integer ratio | Unavailable; never promoted by filtering |
| Robustness and stress | robustness CSV | Direct actual experiment rows | experiment-specific | source precision | No proxy rows; strategy filters |
| Regimes | regimes CSV | Direct measures, rules and transitions | date/fold | source precision | No probabilities; regime/date/replay filters |
| PCA | PCA CSV | Direct variance, loading, correlation and stability | training/test fold | source precision | Components unlabeled; unavailable if filtered out |
| Orders and fills | Phase 8 CSVs | Direct lifecycle records | simulated timestamps | source precision, simulation only | Empty state; symbol/date/replay/run |
| Data quality | data-quality CSV | Direct validation events | event time | categorical | Healthy only with zero events; symbol/date/replay/run |
| Audit | audit CSV | Immutable direct rows | chronological | categorical | Empty state; symbol/date/replay/run |

Filters are validated before source access. A temporal filter excludes rows that lack a trustworthy timestamp instead of guessing or returning zero. Replay checks every present `available_time`, `timestamp`, `event_time`, `date`, `created_at`, `eligible_at`, and `data_availability_date`; all must be no later than the replay bound. Search and exports apply the same replay model.

Exports contain only filtered evidence and record schema version, run ID, date range, filters, replay time, data version, creation time, simulation-only status and source hashes. Search returns only bounded entity type, ID, label, context and internal link fields. Comparison uses exact source values over matched dates and warns on unequal horizons.

Calibrated regime confidence, additive strategy/risk attribution, VaR/CVaR, latency distribution and configured drift thresholds remain explicitly unavailable because accepted exports contain no supporting fields.
