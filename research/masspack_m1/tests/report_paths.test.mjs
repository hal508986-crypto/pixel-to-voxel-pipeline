import assert from 'node:assert/strict';
import test from 'node:test';
import { reportPath } from '../scripts/report_paths.mjs';

test('Windows report paths are stored relative to the repository root', () => {
  assert.equal(reportPath('E:\\repo', 'E:\\repo\\research\\asset.glb'), 'research/asset.glb');
});

test('POSIX report paths are stored relative to the repository root', () => {
  assert.equal(reportPath('/repo', '/repo/research/asset.glb'), 'research/asset.glb');
});
