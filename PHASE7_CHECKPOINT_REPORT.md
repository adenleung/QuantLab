# Phase 7 Revised Completion Report — Checkpoint Only

> Superseded by `PHASE7_COMPLETION_REPORT.md` after the remaining robustness matrix was implemented and independently rerun. This file is retained as checkpoint history.

## A. Status and scope

**Project status: Phases 1–6 complete; Phase 7 checkpoint passed, final acceptance pending.**

Phase 7 is **not complete**. This is an accepted research checkpoint for an offline, deterministic, synthetic-data factor laboratory. It adds no live market connection, brokerage integration, order routing, or production-trading claim.

The final scientific conclusion remains **rejected after multiple-testing correction**. The run attempted 24 predeclared configurations; 4 were nominally significant and 0 survived FDR correction.

## B. Material gaps closed

1. PCA is now fitted only on date-aligned training returns. Its loadings are frozen through each test fold and used as an actual long-only PC1-loading portfolio with transaction costs, maximum-position limits, sector limits, cash, and fold-transition turnover.
2. PCA exports contain correlations between each retained component and every interpretable factor, plus sign-aligned cross-fold loading stability.
3. Leave-one-symbol, leave-one-fold, and leave-one-regime robustness cases rerun validation selection and test portfolio evaluation. Regime exclusion applies to validation selection as well as test evaluation.
4. End-to-end later-price, later-fundamental, later-universe, and later-regime mutation protections are tested independently.
5. Factor, PCA, equal-weight, inverse-volatility, Phase 4 rule, and shuffled baskets share maximum-position and sector constraints.
6. Baselines use the same evaluated dates, next-period returns, formation cadence, all-in cost assumption, and unlevered long-only risk constraints. Cash is the residual where constraints prevent full investment.
7. The no-signal experiment independently generates 20 score panels and return panels, selects on validation data, evaluates on unseen test data, charges turnover costs, and corrects all test hypotheses.
8. Date-level multivariate cross-sectional factor-return regressions report coefficients, observation counts, warnings, and design-matrix condition numbers. The aggregate diagnostic distinguishes ill-conditioned dates from dates with insufficient cross-section.
9. Seven validation objectives are executable through `FactorConfig` and the CLI: mean IC, IC stability, top-quantile excess return, risk-adjusted return, turnover-adjusted return, drawdown, and conservative composite.
10. Holding period changes both formation dates and realized evaluation weights; common baselines follow the same formation cadence.
11. Sector-relative momentum is included in the declared factor family and is formed by sector-relative cross-sectional preprocessing when sufficient peers exist.
12. The manifest records the SHA-256 of the deterministic synthetic dataset and the test-suite result.

Unsupported algebraic proxy robustness rows were removed. Alternative winsorization, delayed fundamentals, and correlation-shock studies are not claimed as completed refits.

## C. PCA evidence

PC1/PC2 explained-variance ratios by fold were 23.68%/18.44%, 21.72%/18.32%, 20.94%/20.07%, and 20.68%/19.59%. Sign-aligned PC1 loading stability was 0.970, 0.927, and 0.257 for folds 2–4; fold 1 has no prior fold and reports 0. PCA/factor correlations include 96 component-factor observations and range from -0.650 to 0.918.

The PCA factor portfolio returned **-11.69% net**. PCA remains unlabeled: correlations and variance explained do not establish an economic factor identity or predictive value.

## D. Walk-forward robustness

The robustness export contains 18 evidence-backed cases:

- 6 leave-one-symbol refits
- 4 leave-one-fold refits
- 4 leave-one-regime refits
- 4 doubled-cost path recalculations

Two of the 18 cases changed the sign of the corresponding result. This supports fragility, not robustness. Leave-one-fold comparisons also change the evaluated time span by design, so their cumulative returns are sensitivity diagnostics rather than equal-horizon performance comparisons.

## E. Future-mutation protections

All four end-to-end protections passed and compare the complete first-fold scores, daily returns, holdings, fold summary, and regimes:

- later price mutation does not change the first fold
- later fundamental mutation does not change the first fold
- later universe-membership mutation does not change the first fold
- later benchmark/regime mutation does not change the first fold

The tests are `test_end_to_end_later_price_mutation_protection`, `test_end_to_end_later_fundamental_mutation_protection`, `test_later_universe_mutation_does_not_change_first_fold`, and `test_later_regime_mutation_does_not_change_first_fold`.

## F. Cost-equivalent baseline comparison

All figures cover the same out-of-sample dates and use 10 bps transaction cost plus 2 bps slippage, the configured holding period, long-only/unlevered exposure, maximum-position limits, sector caps, and cash residuals.

| Portfolio | Net cumulative return |
|---|---:|
| Cash | 0.00% |
| Benchmark | -3.86% |
| Selected factor, gross | -4.78% |
| Selected factor, net | -5.96% |
| Equal weight | -2.74% |
| Inverse volatility | -3.51% |
| Phase 4 rule | 1.53% |
| Shuffled factor | -15.21% |
| Frozen PCA factor | -11.69% |

The selected factor underperformed cash, benchmark, equal weight, inverse volatility, and the Phase 4 rule after costs.

## G. Genuine no-signal experiment

With seed 7, 20 independently generated hypotheses produced a selected validation IC of 0.1111, unseen-test IC of -0.0437, and net test return of -5.13%. Two hypotheses were nominally significant, but **0 survived FDR correction**. The result demonstrates selection noise rather than signal and makes no power claim beyond this deterministic synthetic experiment.

## H. Multivariate regression and validation objectives

The date-level regression evaluated 259 dates. The maximum finite design-matrix condition number was 109,403, below the current 1,000,000 instability threshold; 114 dates lacked enough complete cross-sectional observations for the requested five-factor regression and are explicitly warned rather than silently estimated. This small-universe limitation materially restricts coefficient interpretation.

Alternative validation objectives are active in both configuration and CLI selection. They alter the score used to choose a configuration; they do not retroactively turn the synthetic result into confirmatory evidence.

## I. Tests and deterministic reruns

The complete suite passed **125/125** in 71.372 seconds, preserving all prior tests. The Phase 7 CLI then completed twice with identical seed/configuration and separate output prefixes. All nine analytical CSV pairs matched byte-for-byte.

The deterministic synthetic dataset SHA-256 is `D77590F12A45B96C6D67DE1FA9FA4592304B5D7D35EB5A9E4F41631FF4A6BE4E`. Both manifests record `125 tests passed`.

## J. Export dimensions and hashes

| Export | Rows × columns | SHA-256 |
|---|---:|---|
| scores | 16,248 × 16 | `0705B81C552EFA41EDB5CEB9D74CE2A6006D2C682B4967BFC2A29247D2A69891` |
| configurations | 24 × 12 | `7C8B277102C4FEF43F742F9C18825F88A51B2E4C1AE2965808B5399C9C3ADCB5` |
| daily | 2,880 × 17 | `1090D5C8DEF09CD1F2D1BA3F04F912A4955C7657C3D33F77897011D4EAFAE3D3` |
| folds | 96 × 20 | `915F5D56BE2AB9B53878C9D100C9FBB837DB231A205E6FB1508847CA871E3397` |
| holdings | 8,507 × 17 | `2848C5AB695194FCF5A0258621CE0B43D3CEB9938302C24A2653D018B38D28A4` |
| PCA | 144 × 10 | `4E5A1CA886C194E2C913D54851442DC513F5528C21EEB9D75503B48677025A74` |
| regimes | 120 × 13 | `8AC2D64493617A0B1211320C91B785BE12711FE799113F77AAB643137E665ECC` |
| robustness | 18 × 12 | `A2CED1E0424737DB038938BA5C801070E4A94FDC99CD07330501FCE85681E61E` |
| statistics | 24 × 18 | `CBF9A3991646BD3D3CD0892B1C3A53841E21DE19605EC7A5465A5B7E55BDDD58` |

## K. Scientific conclusion and remaining limitations

The scientific conclusion does **not** improve. Zero hypotheses survived correction; the chosen factor lost 5.96% net and lagged the principal investable baselines; PCA lost 11.69%; robustness included sign failures; and the independent no-signal experiment reproduced nominal significance without corrected discovery.

The checkpoint remains limited by deterministic synthetic prices and fundamentals, six symbols, simplified liquidity/capacity/cost modeling, incomplete cross-sections for many multivariate regressions, and no evidence about real survivorship, corporate actions, borrow, taxes, impact, or execution. These gaps cannot be honestly resolved without a governed point-in-time real dataset and a separately specified empirical study. No GitHub push and no live/brokerage trading were performed.
