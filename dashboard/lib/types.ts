export const SCHEMA_VERSION = "quantlab.dashboard.v1" as const;
export type Row = Record<string,string>;
export type RunManifest = {run_id:string;schema_version:number;simulation_only:boolean;run_classification:string;clock:{state:string;now:string};configuration:Record<string,unknown>;reconciliation:{nav:number;cash:number;costs:number;position_value:number};export_sha256:Record<string,string>};
export type DashboardData = {schemaVersion:typeof SCHEMA_VERSION;loadedAt:string;phase8:RunManifest;phase7:Record<string,unknown>;performance:Row[];snapshots:Row[];positions:Row[];orders:Row[];fills:Row[];audit:Row[];alerts:Row[];quality:Row[];risk:Row[];targets:Row[];intents:Row[];factors:Row[];daily:Row[];folds:Row[];holdings:Row[];pca:Row[];regimes:Row[];robustness:Row[];statistics:Row[]};
