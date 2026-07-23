# QuantLab Phase 9 Dashboard Architecture

## Boundary

The dashboard is a read-only evidence surface for accepted Phase 7 CSV/JSON and Phase 8 CSV/JSON outputs. It has no broker adapter, executable-order endpoint, credential input, leverage, short, derivative, or real-money capability. Dashboard state is separate from scientific data.

## Stack and data flow

`dashboard/` is an isolated Next.js 15 application using TypeScript, React, ECharts, TanStack Table, Zod, and Papa Parse. `lib/data.ts` resolves only declared paths below the project root, validates the Phase 8 manifest, parses source files on the server, and memoizes immutable results. Pages receive display-ready data. The bounded export endpoint caps responses at 500 rows and validates query parameters.

Accepted files → server-only validated loader → page-specific display model → accessible cards/charts/tables.

Scientific calculations remain in Python or accepted exports. JavaScript performs only presentation calculations such as compounding, normalization, and drawdown for a displayed series.

## Page and component map

The shared shell exposes Overview, Portfolio & Performance, Positions & Exposure, Strategies & Attribution, Risk & Stress Tests, Factors, Market Regimes, Correlations & PCA, Paper Execution, Model Drift, Data Quality, Alerts, Audit Logs, Research Runs, Export Centre, and Settings. Shared components are `Shell`, `FilterBar`, `Overview`, `LineChart`, `DataTable`, and `PageContent`.

## Local development

From `dashboard/`, run `npm install`, then `npm run dev`. Production verification uses `npm run lint`, `npm run typecheck`, `npm test`, and `npm run build`. The application expects accepted outputs one directory above `dashboard/`.

## Performance and accessibility

Accepted files are parsed once per server process. Dashboard routes are dynamically rendered so validated URL filters and replay constraints execute in the trusted layer. Page-specific projections prevent unused research tables from reaching the browser. Tables paginate at 15 rows, exports cap at 500 rows, search caps each group, and chart animation is disabled. The UI uses semantic navigation, headings, table captions, visible focus, keyboard controls, chart summaries, responsive breakpoints, skip navigation, and reduced-motion rules.

## Security and troubleshooting

Path resolution rejects traversal outside the project root. Query parameters use Zod allowlists. No arbitrary SQL or file endpoints exist. Errors do not return environment variables or secrets. A missing or malformed source produces the route error boundary with retry. If the application fails during page generation, verify that `phase7-final-acceptance-a-*` and `phase8-verified-a/` are present and unchanged.

## Presentation layer refinement

`app/design-v2.css` is the final visual layer over the original tokens and accessibility rules. `components/Shell.tsx` owns grouped navigation, persistent research-safety context, status metadata, search, and responsive page selection. `components/FilterBar.tsx` owns URL-backed primary and advanced filters. `components/Overview.tsx` composes source-backed KPI, risk-context, chart, and evidence panels. `lib/format.ts` and `components/DataTable.tsx` centralize concise display formatting, raw-value disclosure, and table column visibility. These modules do not calculate or mutate accepted Phase 7–8 evidence.

## Filters, search, replay, comparison and settings

Run/date/range/strategy/symbol/sector/regime/mode/cost/replay filters are URL-backed and validated. Rows with no trustworthy time become unavailable under temporal filters. Search is server-side, grouped, bounded, debounced and abortable. Replay is enforced before page projection, search and export; every known event/effective/available timestamp must be within the bound. Comparison accepts two allowlisted real runs and warns on unequal periods. Versioned settings are stored only in browser local storage under `quantlab.dashboard.settings.v1`.

## Testing and baselines

Run `npm test`, `npm run typecheck`, `npm run lint`, `npm run build`, and `npm run test:e2e`. Baselines live in `dashboard/e2e/acceptance.spec.ts-snapshots`; update intentionally with `npm run test:visual -- --update-snapshots`, inspect them, then verify without the update flag. Test-only enlarged fixtures never replace accepted evidence. `npm audit --offline` checks cached advisories without external disclosure; an online audit requires separate authorization.
