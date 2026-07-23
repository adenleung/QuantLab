# Phase 7 Final Completion Report

## A. Final status

**Project status: Phases 1–7 complete; Phase 8 has not begun.**

Phase 7 is complete as an offline, deterministic, synthetic-data research phase. Completion means the specified research mechanics, robustness experiments, falsification checks, leakage protections, exports, and reproducibility requirements are implemented and verified. It does not mean that the strategy is profitable or suitable for trading.

The scientific conclusion remains **rejected after multiple-testing correction**: 4 of 24 declared configurations were nominally significant and 0 survived FDR correction. No model or robustness variant was promoted because it looked favorable.

## B. Scope completed

The completed implementation includes point-in-time fundamentals and universes, chronological purged/embargoed walk-forward selection, frozen PCA portfolios, interpretable-factor correlations and loading stability, sector-relative momentum, sector and position constraints, independent holding and rebalance controls, cost-equivalent baselines, date-level multivariate factor-return regression with condition reporting, seven active validation objectives, multiple-testing correction, an independent no-signal experiment, four future-mutation protections, and the full robustness matrix.

All score-, selection-, regime-, universe-, data-, or portfolio-affecting robustness changes execute full walk-forward recalculation and refitting. The only path-only experiment is doubled cost, which recomputes net returns from the already realized gross/turnover path and is labeled `path_only_cost_recalculation`.

The declared 24-configuration hypothesis family is unchanged. Robustness variants are sensitivity or falsification experiments, not additional candidates in the confirmatory family.

## C. Frozen PCA and regression evidence

The PCA baseline is fitted on date-aligned training returns, sign-aligned for stability analysis, frozen within each test fold, and implemented as a constrained long-only factor-loading portfolio. Its net return remains **-11.69%**. PC1/PC2 explained-variance ratios by fold are 23.68%/18.44%, 21.72%/18.32%, 20.94%/20.07%, and 20.68%/19.59%. PC1 loading stability is 0.970, 0.927, and 0.257 for folds 2–4; fold 1 has no predecessor. The 96 PCA/interpretable-factor correlations range from -0.650 to 0.918 and are explicitly non-causal and non-labeling.

The date-level multivariate regression evaluates 259 dates. Its maximum finite condition number is 109,403; no finite date exceeds the 1,000,000 ill-conditioning threshold. A total of 114 dates report insufficient complete cross-section rather than estimating unsupported five-factor coefficients. This remains a material small-universe limitation.

## D. Full robustness matrix

The final robustness export has **32 rows × 18 columns**:

- 14 newly required full walk-forward refits
- 6 leave-one-symbol refits
- 4 leave-one-fold refits
- 4 leave-one-regime refits
- 4 doubled-cost path recalculations

Materiality is defined prospectively in the export as an absolute IC change of at least 0.05 or an absolute cumulative net-return change of at least 5 percentage points. “Dependence” means at least one of: a common-fold selection change, a return-sign change, material IC change, or material net-return change.

| New experiment | Variant | Selected configuration changed? | Sign changed? | IC | Net return | Material IC? | Material net? | Dependence? |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Alternative factor lookback | `(5, 15)` | Yes | No | 0.0170 | -1.46% | No | No | Yes |
| Alternative holding period | 3 periods | No | No | 0.0199 | -6.13% | No | No | No |
| Alternative rebalance cadence | every 5 periods | No | No | 0.0199 | -4.53% | No | No | No |
| Alternative winsorization | 10% | No | No | 0.0199 | -5.96% | No | No | No |
| Rank versus z-score | rank | No | No | 0.0199 | -5.96% | No | No | No |
| Sector-neutral toggle | enabled | Yes | No | 0.0600 | -0.69% | No | Yes | Yes |
| Alternative maximum-position cap | 25% | No | No | 0.0199 | -3.40% | No | No | No |
| Higher slippage | 10 bps | No | No | 0.0199 | -6.74% | No | No | No |
| Restricted universe | continuous-history symbols | Yes | **Yes** | 0.0150 | 0.90% | No | **Yes** | Yes |
| Delayed fundamentals | availability +30 days | No | No | 0.0199 | -5.96% | No | No | No |
| Delisted-symbol inclusion | include until data ends | No | No | 0.0199 | -5.96% | No | No | No |
| Missing-data perturbation | remove every 13th MSFT bar after day 60 | Yes | No | 0.0039 | -4.21% | No | No | Yes |
| Correlation shock | 85% common benchmark return | Yes | No | -0.0108 | -3.83% | No | No | Yes |
| Temporally valid shuffled targets | within-date permutation | Yes | No | 0.0012 | -7.81% | No | No | Yes |

The alternative lookback selected `L15` configurations rather than the baseline mixture. Sector neutralization materially changed net return but did not reverse its sign. The continuous-history restriction is the only new case that reversed the aggregate return sign; it is retained as contradictory evidence and is not promoted. Missing data, the correlation shock, and shuffled targets changed selection. The shuffled-target result reduced IC to approximately zero, as expected for a falsification test.

The previously completed leave-one analysis remains fragile: all six leave-one-symbol cases changed at least one fold’s selected configuration; two materially changed IC, one materially changed net return, and excluding JPM reversed the sign. All four leave-one-regime cases changed selection and one materially changed net return. Leave-one-fold cases did not change selection on their common folds. One of the four doubled-cost configuration paths changed sign; cost changes never alter selection or IC.

## E. Temporal and future-mutation protections

All four end-to-end protections passed after the final implementation:

- `test_end_to_end_later_price_mutation_protection`
- `test_end_to_end_later_fundamental_mutation_protection`
- `test_later_universe_mutation_does_not_change_first_fold`
- `test_later_regime_mutation_does_not_change_first_fold`

The targeted command ran all four tests successfully in 720.406 seconds. Each comparison covers complete first-fold scores, daily returns, holdings, fold summaries, and regimes. The shuffled-target falsification permutes outcomes only within the same date/factor cross-section using deterministic date/factor seeds; it never moves targets across time.

## F. Cost-equivalent baseline comparison

The default baseline outputs are unchanged from the accepted checkpoint. All use the same out-of-sample dates, next-period returns, 10 bps transaction cost plus 2 bps slippage, formation/holding and rebalance rules, long-only/unlevered exposure, maximum-position constraints, sector caps, and residual cash.

| Portfolio | Cumulative return |
|---|---:|
| Cash | 0.00% |
| Benchmark, net | -3.86% |
| Selected factor, gross | -4.78% |
| Selected factor, net | -5.96% |
| Equal weight, net | -2.74% |
| Inverse volatility, net | -3.51% |
| Phase 4 rule, net | 1.53% |
| Shuffled-factor baseline, net | -15.21% |
| Frozen PCA factor, net | -11.69% |

No baseline correction was required. The eight non-robustness analytical export hashes are identical to the checkpoint hashes.

## G. Falsification and multiple testing

The independently generated no-signal experiment remains unchanged: 20 independent score panels are selected on validation data and evaluated on unseen test data with turnover costs. The selected validation IC is 0.1111, unseen-test IC is -0.0437, and net return is -5.13%. Two hypotheses are nominally significant and **0 survive FDR correction**.

The separate temporally valid shuffled-target robustness rerun selects different configurations, produces test IC 0.0012 and net return -7.81%, and does not reverse the negative sign. Together these experiments demonstrate that attractive validation statistics and model selection can arise without stable unseen signal.

## H. Tests and deterministic CLI verification

The complete suite passes **125/125**, preserving the accepted test count and all prior tests. The final run completed in 129.063 seconds.

The same Phase 7 CLI configuration was then executed twice with seed 7 and separate output prefixes. The runs completed in 481.7 and 482.4 seconds. All nine analytical CSV pairs match byte-for-byte. Manifest timestamps and path names are intentionally run-specific; the analytical export content is deterministic.

The deterministic synthetic dataset SHA-256 is `D77590F12A45B96C6D67DE1FA9FA4592304B5D7D35EB5A9E4F41631FF4A6BE4E`. Both final manifests record `125 tests passed` and the conclusion `rejected after multiple-testing correction`.

## I. Export dimensions and SHA-256 hashes

| Export | Rows × columns | SHA-256 |
|---|---:|---|
| scores | 16,248 × 16 | `0705B81C552EFA41EDB5CEB9D74CE2A6006D2C682B4967BFC2A29247D2A69891` |
| configurations | 24 × 12 | `7C8B277102C4FEF43F742F9C18825F88A51B2E4C1AE2965808B5399C9C3ADCB5` |
| daily | 2,880 × 17 | `1090D5C8DEF09CD1F2D1BA3F04F912A4955C7657C3D33F77897011D4EAFAE3D3` |
| folds | 96 × 20 | `915F5D56BE2AB9B53878C9D100C9FBB837DB231A205E6FB1508847CA871E3397` |
| holdings | 8,507 × 17 | `2848C5AB695194FCF5A0258621CE0B43D3CEB9938302C24A2653D018B38D28A4` |
| PCA | 144 × 10 | `4E5A1CA886C194E2C913D54851442DC513F5528C21EEB9D75503B48677025A74` |
| regimes | 120 × 13 | `8AC2D64493617A0B1211320C91B785BE12711FE799113F77AAB643137E665ECC` |
| robustness | 32 × 18 | `D030EEBEDC6A991A965C6FC769CCF17006275D4E553765AC30D72D40C96938BC` |
| statistics | 24 × 18 | `CBF9A3991646BD3D3CD0892B1C3A53841E21DE19605EC7A5465A5B7E55BDDD58` |

## J. Unimplemented items and limitations

**No material Phase 7 specification item remains unimplemented.** None of the 14 requested robustness experiments was judged mathematically inapplicable, so no limitation substitute was needed.

Scientific and external-validity limitations remain: deterministic synthetic prices and fundamentals, six symbols, simplified liquidity/capacity/cost modeling, many dates with insufficient complete regression cross-section, and no evidence concerning real survivorship, corporate actions, borrow, taxes, market impact, or execution. These are limitations of what Phase 7 establishes, not omitted Phase 7 engineering requirements.

No GitHub push was performed. No live data, brokerage connectivity, order preparation, autonomous trading, leverage, short selling, derivatives, reinforcement learning, or real-money capability was added.

## K. Final scientific conclusion

The conclusion remains **rejected after multiple-testing correction**. Zero of 24 declared hypotheses survived FDR correction. The selected factor lost 5.96% net, underperformed cash and the principal investable baselines, and showed dependence on symbols, regimes, universe definition, preprocessing choices, missing observations, and correlation structure. The one favorable restricted-universe sign reversal is contradictory robustness evidence, not grounds for model replacement.

Phase 7 is complete because the specified research questions and failure modes were implemented, tested, exported, and reported honestly—not because the strategy became profitable. Phase 8 has not begun.
