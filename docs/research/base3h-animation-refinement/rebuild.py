#!/usr/bin/env python3
"""Rebuild archived base3h research candidates from frozen text inputs, never the canonical outputs."""
from __future__ import annotations
import argparse
import base64
import gzip
import hashlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = json.loads((HERE / 'manifest.json').read_text(encoding='utf-8'))
V2 = ('baseline0', 'baseline1', 'round1_candA', 'round1_candB', 'round1_candC', 'round2', 'final_best')
V1 = ('baseline', 'round1_candA', 'round2', 'round3', 'round4_best', 'single_agent_ctrl/iter1', 'single_agent_ctrl/iter2', 'single_agent_ctrl/final')
VIEW_IDS = dict(zip(V2, ('baseline0', 'baseline1', 'r1_candA', 'r1_candB', 'r1_candC', 'round2', 'final_best')))

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def resolve(rel):
    return HERE / MANIFEST['aliases'].get(rel, rel)

def load(rel):
    return json.loads(resolve(rel).read_text(encoding='utf-8'))

def check_sources():
    for rel, meta in MANIFEST['files'].items():
        p = HERE / rel
        if hashlib.sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest() != meta['sha256']:
            raise ValueError(f'Source hash mismatch: {rel}')
    for rel in MANIFEST['aliases']:
        if not resolve(rel).is_file():
            raise ValueError(f'Broken alias: {rel}')
    a = load('exp_v2/baseline1/configs/voxel_base3h_ref_animations.json')
    b = load('exp_v2/final_best/anim_final_best.json')
    assert a['fps'] == b['fps'] == 24
    assert all(a['clips'][c] == b['clips'][c] for c in ('Idle', 'Walk', 'Jump'))
    assert a['clips']['Dash'] != b['clips']['Dash']
    skel = load('exp/baseline/configs/voxel_base3h_ref_skeleton.json')
    assert len(skel['bones']) == 16 and skel['vox_per_meter'] == 70.0
    assert [b['clips'][c]['frames'] for c in ('Idle', 'Walk', 'Dash', 'Jump')] == [48, 24, 16, 28]
    assert all(b['clips'][c]['loop'] == (c != 'Jump') for c in b['clips'])
    for cname, clip in b['clips'].items():
        for bone, keys in clip['bones'].items():
            assert [k['frame'] for k in keys] == list(range(clip['frames'] + 1)), (cname, bone)
            assert all(math.isfinite(x) for k in keys for v in (k['euler'], k.get('offset', ())) for x in v)
    print(f"Source hashes OK: {len(MANIFEST['files'])} files, {len(MANIFEST['aliases'])} aliases; final clip invariance OK")

def prepare(out, repo):
    # Original scripts expect a sandbox-specific sibling clone. Change only import paths in scratch copies.
    # Archived sources are untouched. The old archive also omitted an input alias required by v2 generators.
    for rel in MANIFEST['files']:
        if rel.startswith(('exp/', 'exp_v2/')):
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / rel, dest)
    for rel, target in MANIFEST['aliases'].items():
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / target, dest)
    for p in out.rglob('*.py'):
        src = p.read_text(encoding='utf-8')
        for old in ('Path(__file__).resolve().parents[2] / "repo" / "pixel-to-voxel-pipeline"', 'ROOT_DIR / "repo" / "pixel-to-voxel-pipeline"', 'EXP_ROOT.parent / "repo" / "pixel-to-voxel-pipeline"', 'WORKSPACE_ROOT / "repo" / "pixel-to-voxel-pipeline"'):
            src = src.replace(old, f'Path({str(repo)!r})')
        src = src.replace('EXP_ROOT / "tools" / "gltf-validator" / "node_modules" / "gltf-validator"', f'Path({str(repo / "external/gltf-validator/node_modules/gltf-validator")!r})')
        p.write_text(src, encoding='utf-8')

def check_repo(repo):
    rev = MANIFEST['base_revision']
    # Allow a later checkout/PR only if the three actual source inputs remain identical to the pinned revision.
    paths = ('scripts/build_voxel_base3h_ref.py', 'scripts/audit_animation.py', 'scripts/gltf_rig_eval.py')
    for rel in paths:
        original = subprocess.check_output(['git', '-C', str(repo), 'show', f'{rev}:{rel}'])
        if original.replace(b'\r\n', b'\n') != (repo / rel).read_bytes().replace(b'\r\n', b'\n'):
            raise ValueError(f'{rel} differs from pinned {rev}; use a detached worktree')

def run(*args):
    subprocess.run([sys.executable, *map(str, args)], check=True)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--check-only', action='store_true', help='Verify source hashes and non-Dash JSON regression; no dependencies')
    ap.add_argument('--repo-root', type=Path, default=HERE.parents[2] if len(HERE.parents) > 2 else Path.cwd())
    ap.add_argument('--out-dir', type=Path, help='New/empty scratch directory, e.g. outputs/base3h_refinement_rebuild')
    ap.add_argument('--include-v1', action='store_true')
    ap.add_argument('--audit', action='store_true', help='Re-run archived v2 audit on rebuilt GLBs (requires repository validator setup)')
    args = ap.parse_args()
    check_sources()
    if args.check_only:
        return
    if args.out_dir is None:
        ap.error('--out-dir is required')
    out, repo = args.out_dir.resolve(), args.repo_root.resolve()
    if out == repo or out.is_relative_to(HERE) or out.is_relative_to(repo/'outputs'/'voxel_base3h_ref'):
        ap.error('Use a separate scratch directory, never canonical outputs or this source archive')
    if out.exists() and any(out.iterdir()):
        ap.error('--out-dir must be new or empty')
    check_repo(repo)
    out.mkdir(parents=True, exist_ok=True)
    prepare(out, repo)
    results = {}
    folders = [('exp_v2', c) for c in V2]
    if args.include_v1:
        folders += [('exp', c) for c in V1]
    for version, c in folders:
        folder = out/version/c
        cfg = folder/'configs'/'voxel_base3h_ref_animations.json'
        if version == 'exp_v2' and c == 'final_best':
            cfg = folder/'anim_final_best.json'
        if c in ('baseline0', 'baseline'):
            expected_cfg = json.loads(cfg.read_text(encoding='utf-8'))
            run(repo/'scripts/build_voxel_base3h_ref.py', '--out-dir', folder)
            assert expected_cfg == json.loads(cfg.read_text(encoding='utf-8')), 'Baseline config differs from archived source'
        else:
            run(out/'exp/scripts/exp_builder.py', '--anim-json', cfg, '--out-dir', folder)
        glb = folder/'voxel_base3h_ref.glb'
        key = glb.relative_to(out).as_posix()
        actual = digest(glb); expected = MANIFEST['glbs'][key]['sha256']
        results[key] = {'sha256': actual, 'expected_sha256': expected, 'exact_match': actual == expected}
    for c in V2:
        if args.audit:
            folder=out/'exp_v2'/c
            run(out/'exp_v2/scripts/exp_v2_audit.py','--glb',folder/'voxel_base3h_ref.glb','--out-dir',folder/'analysis_rebuilt')
    bundle={}
    for c, cid in VIEW_IDS.items():
        key=f'exp_v2/{c}/voxel_base3h_ref.glb'
        meta=load(f'viewer_data/{cid}.json')
        if not results[key]['exact_match']:
            # Do not attach historical measurements or scores to a different binary.
            meta={'id':cid,'label':meta['label']+' (rebuilt; hash differs)','audit':{},'eval':None,'traj':{}}
        meta['glb_gz_b64']=base64.b64encode(gzip.compress((out/key).read_bytes(),mtime=0)).decode('ascii')
        bundle[cid]=meta
    template=(HERE/'viewer_dash_v2_1.template.html').read_text(encoding='utf-8')
    (out/'comparison_viewer.html').write_text(template.replace('__BUNDLE_JSON__',json.dumps(bundle,ensure_ascii=False)),encoding='utf-8')
    (out/'rebuild_hashes.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
    print(f"Rebuilt {len(results)} GLBs, {sum(x['exact_match'] for x in results.values())} exact archive hashes; see {out/'rebuild_hashes.json'}")

if __name__ == '__main__':
    main()
