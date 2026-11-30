// Copies the shared contest data into src/content/ (BALLOTVIEW_SPEC.md section 17): Next.js does not
// resolve files outside frontend/. Runs before dev, build and typecheck. The copies are gitignored.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));

for (const name of ["co-2026.json", "co-county-clerks.json"]) {
  const target = resolve(here, "../src/content", name);
  mkdirSync(dirname(target), { recursive: true });
  copyFileSync(resolve(here, "../../shared/contests", name), target);
}
