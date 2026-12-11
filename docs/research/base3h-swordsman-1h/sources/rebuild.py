#!/usr/bin/env python3
"""Regenerate frozen 1H sword research outside the archive; never overwrite historical records."""
from __future__ import annotations
import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = '82ffd0172ab7419aa3ddf6d3fee243334e81767a'
BASE_CLIPS = ('Idle', 'Walk', 'Dash', 'Jump')
SWORD_CLIPS = ('Sword_Idle', 'Sword_Walk', 'Sword_Dash', 'Sword_Slash_01', 'Sword_Slash_02', 'Sword_Slash_03', 'Sword_Combo', 'Sword_Thrust', 'Sword_Guard')


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def check_sources(repo):
    cfg = load(ROOT / 'final_best/animations.json')
    base = load(repo / 'configs/voxel_base3h_ref_animations.json')
    skel = load(repo / 'configs/voxel_base3h_ref_skeleton.json')
    sword_skel = load(ROOT / 'final_best/skeleton.json')
    weapon = next(x for x in skel['optional_sockets'] if x['name'] == 'Weapon_R')
    if sword_skel['bones'] != skel['bones'] + [weapon]:
        raise ValueError('Base 16 and weapon socket do not match the frozen research skeleton')
    if cfg['fps'] != 24 or base['fps'] != 24 or tuple(cfg['clips']) != BASE_CLIPS + SWORD_CLIPS:
        raise ValueError('Unexpected clip contract')
    if any(cfg['clips'][n] != base['clips'][n] for n in BASE_CLIPS):
        raise ValueError('Base motion differs from frozen 1H baseline')
    names = {b['name'] for b in skel['bones']}
    for name, clip in cfg['clips'].items():
        for bone, keys in clip['bones'].items():
            if bone not in names or len(keys) != clip['frames'] + 1:
                raise ValueError(f'{name}/{bone}: invalid dense track')
            for i, key in enumerate(keys):
                if key['frame'] != i or any(len(key.get(k, [0,0,0])) != 3 or not all(math.isfinite(v) for v in key.get(k,[0,0,0])) for k in ('euler','offset')):
                    raise ValueError(f'{name}/{bone}/{i}: invalid key')
    print('PASS: common skeleton/socket, 4 inherited clips, 13 dense finite clips')
    return cfg


def run(gen, name, *args):
    subprocess.run([sys.executable, str(gen / name), *map(str,args)], check=True, cwd=gen.parent.parent)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--repo', type=Path, required=True, help='Detached checkout of research revision')
    ap.add_argument('--out-dir', type=Path, help='New or empty scratch directory')
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check-only', action='store_true')
    mode.add_argument('--verify-final', action='store_true', help='Build final directly from frozen JSON; audit standard and two swap variants')
    mode.add_argument('--all', action='store_true', help='Regenerate all stages and comparison viewer')
    ap.add_argument('--no-render', action='store_true', help='Skip final/round preview rendering; baseline and blocking still render in --all')
    args = ap.parse_args()
    repo = args.repo.resolve()
    cfg = check_sources(repo)
    if args.check_only:
        return
    rev = subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'], text=True).strip()
    if rev != BASE:
        raise ValueError(f'Historical rebuild requires {BASE}; use a detached worktree. New weapon experiments should use current main instead.')
    if args.out_dir is None:
        ap.error('--out-dir required for generation')
    out = args.out_dir.resolve()
    if out == repo or out.is_relative_to(ROOT) or out.is_relative_to(repo/'outputs'/'voxel_base3h_ref'):
        ap.error('Use a separate scratch directory, not the archive or common output')
    if out.exists() and any(out.iterdir()):
        ap.error('--out-dir must be new or empty')
    node_tools = repo.parent/'tools_node'
    if not (node_tools/'node_modules'/'gltf-validator').is_dir():
        ap.error(f'Install npm gltf-validator in {node_tools} first')
    out.mkdir(parents=True, exist_ok=True)
    # Historical reports/evaluations are inputs, not newly conducted visual reviews.
    for p in ('baseline','blocking','round_01','round_02','round_03','final_best','rubric'):
        shutil.copytree(ROOT/p, out/p)
    shutil.copytree(ROOT/'sources',out/'sources')
    gen = out/'sources/generators'
    final = out/'final_best'
    run(gen,'weapon_sword_1h.py','--repo-root',repo,'--out-glb',final/'sword_1h.glb','--out-json',final/'weapon_definition.json')
    extra = ['--no-render'] if args.no_render else []
    if args.all:
        run(gen,'gen_baseline.py','--repo-root',repo,'--out-dir',out/'baseline','--node-tools-dir',node_tools)
        run(gen,'gen_blocking_candidates.py','--repo-root',repo,'--out-root',out/'blocking','--node-tools-dir',node_tools)
        for i in range(1,4):
            run(gen,f'gen_round{i}.py','--repo',repo,'--out',out/f'round_{i:02d}',*extra)
        run(gen,'gen_final_best.py','--repo',repo,'--research',out,'--out',final,*extra)
        if load(final/'animations.json')['clips'] != cfg['clips']:
            raise ValueError('Rebuilt selection differs from frozen motion data')
        run(gen,'build_swordsman_viewer.py','--research',out,'--out',out/'viewer/comparison_viewer.html')
        audits = [final/'audit.json',final/'weapon_swap_test/audit_short_46vox.json',final/'weapon_swap_test/audit_long_80vox.json']
    else:
        sys.path.insert(0,str(gen))
        from swordsman_rig import load_base_ref, export_swordsman_glb
        from swordsman_audit import audit_swordsman_glb
        from weapon_sword_1h import STANDARD_SWORD_1H, SHORT_SWORD_1H, LONG_SWORD_1H
        ref = load_base_ref(repo)
        audits=[]
        for label,spec in [('standard',STANDARD_SWORD_1H),('short_46vox',SHORT_SWORD_1H),('long_80vox',LONG_SWORD_1H)]:
            folder = final if label=='standard' else final/'weapon_swap_test'
            folder.mkdir(exist_ok=True)
            glb = folder/('swordsman_final.glb' if label=='standard' else f'swordsman_{label}.glb')
            audit = folder/('audit.json' if label=='standard' else f'audit_{label}.json')
            telemetry = folder/('telemetry.json' if label=='standard' else f'telemetry_{label}.json')
            export_swordsman_glb(ref,glb,cfg,spec)
            audit_swordsman_glb(glb,repo,node_tools,audit,telemetry)
            audits.append(audit)
        if not args.no_render:
            from swordsman_render import render_preview_bundle
            render_preview_bundle(final/'swordsman_final.glb',final/'telemetry.json',repo,final/'previews',tag='Frozen Final')
    for p in audits:
        if not load(p)['gates']['all_technical_gates_pass']:
            raise RuntimeError(f'Final technical gates failed: {p}')
    print('PASS: final technical gates for standard/short/long. Historical visual scores were not re-evaluated.')


if __name__ == '__main__':
    main()
