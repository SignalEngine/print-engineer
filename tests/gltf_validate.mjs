// Khronos glTF-Validator over one .glb: prints "errors: N", exit 1 on any error, exit 2 if the package is not found.
// Looks in $GLTF_VALIDATOR_DIR, then ~/.cache/gltf-validator, then `npm root -g`.
import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { homedir } from "node:os";

function load() {
  const places = [() => process.env.GLTF_VALIDATOR_DIR, () => `${homedir()}/.cache/gltf-validator`,
                  () => execSync("npm root -g").toString().trim()];
  for (const place of places) {
    const dir = place();
    if (!dir) continue;
    try {
      return createRequire(`${dir}/`)("gltf-validator");
    } catch (e) {
      if (e.code !== "MODULE_NOT_FOUND") throw e;
    }
  }
  console.error("gltf-validator not found");
  process.exit(2);
}

const report = await load().validateBytes(new Uint8Array(readFileSync(process.argv[2])));
const { numErrors, messages } = report.issues;
console.log(`errors: ${numErrors}`);
for (const m of messages.filter((m) => m.severity === 0)) console.log(`${m.code} ${m.pointer ?? ""} ${m.message}`);
process.exit(numErrors ? 1 : 0);
