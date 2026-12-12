#!/usr/bin/env node
// Khronos glTF Validatorを用いてGLB群を検証し、機械可読な結果を保存する。
import { createRequire } from 'node:module';
import { basename, resolve } from 'node:path';
import { readFile, readdir, writeFile } from 'node:fs/promises';
import { reportPath } from './report_paths.mjs';

const root = resolve(import.meta.dirname, '..', '..', '..');
const validatorFile = resolve(root, 'external/gltf-validator/node_modules/gltf-validator/index.js');
const require = createRequire(import.meta.url);
const validator = require(validatorFile);

const args = process.argv.slice(2);
let output = resolve(root, 'research/masspack_m1/reports/m1_1_motion_audit/gltf_validation.json');
const files = [];
for (let i = 0; i < args.length; i += 1) {
  if (args[i] === '--out') output = resolve(args[++i]);
  else files.push(resolve(args[i]));
}
if (!files.length) {
  const dir = resolve(root, 'research/masspack_m1/reports/m1_1_motion_audit/glb');
  for (const name of await readdir(dir)) if (name.toLowerCase().endsWith('.glb')) files.push(resolve(dir, name));
}

const results = [];
for (const file of files.sort()) {
  try {
    const bytes = await readFile(file);
    const report = await validator.validateBytes(new Uint8Array(bytes), {
      uri: basename(file), format: 'glb', writeTimestamp: false, maxIssues: 0,
    });
    results.push({ file: reportPath(root, file),
      errors: report.issues.numErrors, warnings: report.issues.numWarnings,
      infos: report.issues.numInfos, hints: report.issues.numHints, issues: report.issues.messages });
  } catch (error) {
    results.push({ file: basename(file), errors: 1, warnings: 0, status: 'validator_failed', message: String(error) });
  }
}
const summary = {
  schema: 'pixel-to-voxel-pipeline/gltf-validation-v1',
  validator_version: validator.version(),
  files: results.length,
  passed: results.filter((row) => row.errors === 0 && row.warnings === 0).length,
  error_files: results.filter((row) => row.errors > 0).map((row) => row.file),
  warning_files: results.filter((row) => row.warnings > 0).map((row) => row.file),
  results,
};
await writeFile(output, `${JSON.stringify(summary, null, 2)}\n`, 'utf8');
  console.log(JSON.stringify({ ...summary, results: undefined, output: reportPath(root, output) }, null, 2));
if (summary.error_files.length) process.exitCode = 1;
