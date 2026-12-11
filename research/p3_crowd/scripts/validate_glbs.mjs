#!/usr/bin/env node
// 正式素体とPython/C++比較用GLBをKhronos公式validatorで検証する。
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const validator = require("../../../external/gltf-validator/node_modules/gltf-validator");
const [outputPath, ...assets] = process.argv.slice(2);
if (!outputPath || assets.length === 0) {
  console.error("usage: node validate_glbs.mjs <output.json> <asset.glb> [...]");
  process.exit(2);
}

const results = [];
for (const assetPath of assets) {
  const absolutePath = path.resolve(assetPath);
  const bytes = await fs.readFile(absolutePath);
  const report = await validator.validateBytes(new Uint8Array(bytes), {
    uri: path.basename(absolutePath), format: "glb", writeTimestamp: false, maxIssues: 0,
  });
  if (!report.issues || typeof report.issues.numErrors !== "number" || typeof report.issues.numWarnings !== "number") {
    throw new Error(`Khronos validator returned an unexpected report for ${absolutePath}`);
  }
  results.push({
    file: path.relative(process.cwd(), absolutePath).replaceAll("\\", "/"),
    assetVersion: report.info?.version ?? null,
    generator: report.info?.generator ?? null,
    issues: {
      errors: report.issues.numErrors,
      warnings: report.issues.numWarnings,
      infos: report.issues.numInfos,
      hints: report.issues.numHints,
    },
    messages: report.issues.messages,
    pass: report.issues.numErrors === 0 && report.issues.numWarnings === 0,
  });
}

const output = { validator: validator.version(), assets: results, all_pass: results.every((row) => row.pass) };
await fs.mkdir(path.dirname(path.resolve(outputPath)), { recursive: true });
await fs.writeFile(outputPath, `${JSON.stringify(output, null, 2)}\n`, "utf8");
console.log(JSON.stringify(output, null, 2));
if (!output.all_pass) process.exit(1);
