// Copies shared/contests/co-2026.json into src/content/ (BALLOTVIEW_SPEC.md section 17): Next.js does not
// resolve files outside frontend/. Runs before dev, build and typecheck. The copy is gitignored.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const source = resolve(here, "../../shared/contests/co-2026.json");
const target = resolve(here, "../src/content/co-2026.json");

mkdirSync(dirname(target), { recursive: true });
copyFileSync(source, target);
