import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const viewerRoots = [root, path.resolve(root, '../..')];
const viewerRoot = viewerRoots.find(candidate => fs.existsSync(path.join(candidate, 'viewer/deterministic_rng.js')));
if (!viewerRoot) throw new Error('viewer/deterministic_rng.js was not found in the P3 project or its repository root');
const { buildIncompatibleMap, generateNpcDeterministic, SLOTS_ORDER } =
  await import(pathToFileURL(path.join(viewerRoot, 'viewer/deterministic_rng.js')).href);
const profilesCfg = JSON.parse(fs.readFileSync(path.join(root, 'configs/npc_profiles.json'), 'utf8'));
const harmoniesCfg = JSON.parse(fs.readFileSync(path.join(root, 'configs/color_harmonies.json'), 'utf8'));
const golden = JSON.parse(fs.readFileSync(path.join(root, 'tests/golden_vectors/npc_rng_1000.json'), 'utf8'));

// Load all part metadata from parts/*/*.meta.json
const metas = {};
const localParts = path.join(root, 'parts');
const partsRoot = fs.existsSync(localParts) ? localParts : path.join(root, 'fixtures/parts');
for (const slot of fs.readdirSync(partsRoot)) {
  const sdir = path.join(partsRoot, slot);
  if (!fs.statSync(sdir).isDirectory()) continue;
  for (const fn of fs.readdirSync(sdir)) {
    if (!fn.endsWith('.meta.json')) continue;
    const m = JSON.parse(fs.readFileSync(path.join(sdir, fn), 'utf8'));
    metas[m.asset_id] = m;
  }
}
const incompatMap = buildIncompatibleMap(metas);

let matched = 0;
let retryMatched = 0;
for (const tc of golden.cases) {
  const got = generateNpcDeterministic(tc.seed, tc.requested_job_id, profilesCfg, harmoniesCfg, incompatMap);
  const exp = tc.expected;
  assert.equal(got.job_id, exp.job_id, `seed=${tc.seed} job_id mismatch`);
  assert.equal(got.harmony_id, exp.harmony_id, `seed=${tc.seed} harmony_id mismatch`);
  assert.equal(got.conflict_retries, exp.conflict_retries, `seed=${tc.seed} conflict_retries mismatch`);
  assert.equal(got.fallback_applied, exp.fallback_applied, `seed=${tc.seed} fallback_applied mismatch`);
  for (const s of SLOTS_ORDER) {
    assert.equal(got.parts[s], exp.parts[s], `seed=${tc.seed} slot=${s} mismatch`);
  }
  assert.deepEqual(got.colors, exp.colors, `seed=${tc.seed} colors mismatch`);
  matched++;
  if (exp.conflict_retries > 0) retryMatched++;
}

console.log(JSON.stringify({
  language: 'javascript',
  runtime: process.version,
  total_cases: golden.cases.length,
  matched,
  retry_cases_matched: retryMatched,
  pass: matched === golden.cases.length,
}, null, 2));
