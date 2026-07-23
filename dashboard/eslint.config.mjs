import { FlatCompat } from "@eslint/eslintrc";
import { fileURLToPath } from "node:url";
import { dirname } from "node:path";
const here=dirname(fileURLToPath(import.meta.url));
const compat=new FlatCompat({baseDirectory:here});
const config=[...compat.extends("next/core-web-vitals","next/typescript"),{ignores:[".next/**","out/**","build/**","next-env.d.ts"]}];
export default config;
