"""outputs の仕訳を確認・適用し、コードとシーンの参照を検証する。"""

import argparse
import json
import os
from pathlib import Path
import re
import stat

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
ARCHIVE = "outputs/_experimental"
PRODUCTION = set("""
    ibuki_v2 akane taisho_exorcist talion swordswoman hilde humanoid_base3h voxel_base3h_ref archer axe_warrior heavy_knight
    mage sister spearman thief char_creator enemies dragon_rigged96 dragon_boss_arena bosses
    drpg_cave_60x60 srpg_lakeside_20x20 srpg_mountain_30x30 srpg_field_30x30
    srpg_harbor_town_v3 srpg_demon_castle_v2 srpg_chests srpg_terrain srpg_mountain action_lab
""".split())
CURRENT = set("""
    drpg_cave_60x60 srpg_lakeside_20x20 srpg_mountain_30x30 srpg_field_30x30
    srpg_harbor_town_v3 srpg_demon_castle_v2 srpg_chests enemies
""".split())
CANDIDATE = "browser_gemini_test"
EDITOR_TEST = f"outputs/{CANDIDATE}/anim_editor_verify"
CATEGORIES = {
    "legacy_phases": "glb vox renders",
    "ab_tests": """tree_ab tree_ab24 harbor_buildings24 dragon_breath_ab knight96 showcase_v2
        tactics_lab_terrain tactics_lab_units party3h wave2_jobs anim_editor_verify""",
    "superseded_v1_v2": """ibuki slime skeleton dragon dragon_rigged srpg_harbor_town
        srpg_harbor_town_v2 harbor_town harbor_town_v2 srpg_demon_castle srpg_castle_interior
        srpg_castle_pixel srpg_town srpg_diorama""",
}
SAVE_TARGETS = {
    "outputs/char_creator/saved_build.txt",
    "outputs/renders/lineup_capture.png",
    "outputs/renders/tactics_terrain",
    "outputs/renders/phase7",
    "outputs/renders/phase8",
    "outputs/bosses/blackflame_dragon/blackflame_dragon_edited.glb",
}
# 追加調査で既存ビルドが入力として利用していると確認したパス。
BUILD_INPUTS = {
    "phase4_optimizer": ["vox/phase3_L5_full_6layers_pbr_joints.vox"],
    "run_phase5_rig_anim": ["vox/phase4_optimized_female_swordsman.vox"],
    "run_phase6_mesh_opt": ["vox/phase5_female_swordsman_rigged.vox", "vox/chest_64px_G_hull.vox"],
    "summarize_phase7": ["renders/phase7"],
    "build_dragon_rigged96": ["dragon_rigged/renders"],
    "build_swordswoman": ["knight96/glb/knight96.glb", "skeleton/glb/skeleton.glb", "slime/glb/slime.glb"],
    "build_harbor_buildings24": ["srpg_harbor_town_v2/glb/cottage_l.glb"],
    "build_srpg_harbor_town_v2": [
        "showcase_v2/glb/w_sword.glb", "harbor_town_v2/reference/harbor_town_v2_voxel_art_gpt.png",
    ],
    "export_scene_viewer": ["srpg_harbor_town_v2"],
    "build_srpg_diorama_demo": ["showcase_v2/glb"],
    "build_tree_ab24": ["tree_ab/reference"],
    "trace_voxel_ref": ["tree_ab/reference"],
}
PATH_LITERAL = re.compile(r"(?<![\w-])outputs[/\\]+[\w-][\w./\\-]*", re.I)
PATH_JOIN = re.compile(r'(?:"outputs"|\bOUTPUTS)(?P<parts>(?:\s*/\s*"[^"\n]+")+)', re.I)
CATALOGS = {"outputs/ASSET_CATALOG.json", "outputs/ASSET_CATALOG.md"}
LABELS = {
    "production": "正アセット",
    "candidate": "候補アセット",
    "legacy_referenced": "既存参照を守るため残置した旧アセット・試験",
    "experimental": "退避した試験・旧アセット",
}


def rel(path):
    return path.relative_to(ROOT).as_posix()


def extract_paths(line):
    joined = PATH_JOIN.sub(lambda match: "outputs/" + "/".join(re.findall(r'"([^"]+)"', match["parts"])), line)
    return [re.sub(r"[/\\]+", "/", match[0]).rstrip("/") for match in PATH_LITERAL.finditer(joined)]


def affected(folder, target):
    folder, target = folder.casefold(), target.casefold()
    return target == folder or target.startswith(folder + "/")


def check_location(path):
    if not path.resolve().is_relative_to(ROOT / "outputs"):
        raise ValueError(f"outputs 外のパスです: {path}")
    if path.exists() and path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"再解析ポイントは対象外です: {path}")


def raise_walk_error(error):
    raise error


def inventory():
    check_location(OUTPUTS)
    files = {}
    for folder, dirs, names in os.walk(OUTPUTS, onerror=raise_walk_error):
        for name in dirs + names:
            check_location(Path(folder) / name)
        for name in names:
            path = Path(folder) / name
            if rel(path) not in CATALOGS:
                info = path.stat()
                files[rel(path)] = (info.st_size, info.st_mtime_ns, info.st_ino)
    return files


def references():
    refs = set()

    def add(source, target, kind, number=0):
        refs.add((source, target, kind, number))

    viewer = ROOT / "viewer/src/main.cpp"
    code = [
        *(path for path in (ROOT / "viewer/src").rglob("*") if path.is_file()),
        *(path for path in (ROOT / "tools").rglob("*") if path.is_file()),
        ROOT / "scripts/patch_glb_animations.py",
        *(ROOT / "scripts" / f"{name}.py" for name in (
            "build_drpg_cave_60x60", "build_srpg_lakeside_20x20", "build_enemy_golem",
            "build_enemy_skeleton_spear", "build_enemy_slime_v2", "build_enemy_wyvern",
            "build_enemy_zombie", "build_hilde",
        )),
    ]
    for path in code:
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            for target in extract_paths(line):
                if path.parent.name == "scripts" and path.name != "patch_glb_animations.py":
                    if target != "outputs/ibuki_v2/glb/ibuki_v2.glb" and not affected("outputs/ibuki", target):
                        continue
                add(rel(path), target, "save_target" if target in SAVE_TARGETS else "code_input", number)
            if path == viewer:
                # ディレクトリと別の文字列を結合して開く戦術デモのファイル。
                for filename in re.findall(r'"((?:tile|unit)_\w+\.glb)"', line):
                    folder = "terrain" if filename.startswith("tile_") else "units"
                    add(rel(path), f"outputs/tactics_lab_{folder}/glb/{filename}", "code_input", number)
                for name in re.findall(r'renderTacticsMap\("(\w+)"', line):
                    add(rel(path), f"outputs/tactics_lab_terrain/demo_maps/{name}.txt", "code_input", number)

    for path in OUTPUTS.rglob("*.scene"):
        kind = "current_scene" if path.relative_to(OUTPUTS).parts[0] in CURRENT else "legacy_scene"
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            token = line.split()[0].replace("\\", "/")
            target = (ROOT / token).resolve()
            if target.is_relative_to(OUTPUTS):
                add(rel(path), rel(target), kind, number)
            elif extract_paths(token):
                raise ValueError(f"シーンのリポジトリ外参照: {rel(path)}:{number}: {token}")

    for script, targets in BUILD_INPUTS.items():
        for target in targets:
            add(f"scripts/{script}.py", f"outputs/{target}", "build_input")
    for source, targets in supplemental_references():
        for target in targets:
            add(source, target, "scene_asset")
    for path in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")]:
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            for link in re.findall(r"\]\(([^()\s]+)\)", line):
                if re.match(r"^(?:\.\./|\.?/)?outputs/", link):
                    target = (path.parent / link).resolve()
                    if target.is_relative_to(OUTPUTS):
                        add(rel(path), rel(target), "documentation_link", number)
    return sorted(refs)


def supplemental_references():
    """ブラウザ用のマップと同梱ボスビューワーのモデル参照を追う。"""
    for name in ("srpg_field_30x30", "srpg_mountain_30x30"):
        directory = OUTPUTS / name / "scene"
        layout = directory / "layout.json"
        html = directory / "viewer.html"
        units = json.loads(layout.read_text(encoding="utf-8"))["units"]
        inline_units = re.search(r"^const UNITS = (.+);$", html.read_text(encoding="utf-8"), re.M)
        for path, models in ((layout, units), (html, json.loads(inline_units[1]))):
            yield rel(path), [rel((directory / unit["glb"]).resolve()) for unit in models]
    scene = OUTPUTS / "srpg_field_30x30/scene_cpp.json"
    models = extract_paths(scene.read_text(encoding="utf-8"))
    yield rel(scene), sorted(set(models))

    bosses = OUTPUTS / "bosses"
    if bosses.is_dir():
        dragon = bosses / "blackflame_dragon"
        wolf = bosses / "ice_wolf_guardian"
        tiger = bosses / "magma_tiger"
        configs = (
            (dragon / "vfx/blackflame_dragon_vfx.json", dragon),
            (wolf / "ice_wolf_vfx_config.json", wolf),
            (tiger / "vfx/magma_tiger_vfx.json", tiger / "vfx"),
        )
        for config, base in configs:
            if not config.is_file():
                continue
            paths = re.findall(r'"(?:model|glb_asset|vfx_glb)"\s*:\s*"([^"]+)"', config.read_text(encoding="utf-8"))
            yield rel(config), [rel(base / path) for path in paths]
        for html in (dragon / "viewer.html", wolf / "ice_wolf_vfx_viewer.html"):
            paths = re.findall(
                r'(?:fetch\(|loader\.load\(|"model"\s*:\s*)["\x27]((?:\./)?[\w/.-]+\.glb)["\x27]',
                html.read_text(encoding="utf-8"),
            )
            yield rel(html), [rel(html.parent / path) for path in paths]


def classify(refs):
    categories = {name: category for category, names in CATEGORIES.items() for name in names.split()}
    directories = sorted(rel(path) for path in OUTPUTS.iterdir() if path.is_dir() and rel(path) != ARCHIVE)
    if (ROOT / EDITOR_TEST).is_dir():
        directories.append(EDITOR_TEST)
    entries = []
    for old in directories:
        name = Path(old).name
        destination, category = old, None
        if name in PRODUCTION:
            status = "production"
        elif name == CANDIDATE:
            status = "candidate"
        elif any(affected(old, target) for _, target, _, _ in refs):
            status = "legacy_referenced"
        else:
            category = categories[name]
            status = "experimental"
            destination = f"{ARCHIVE}/{category}/{name}"
        entries.append({
            "classification": status, "category": category, "original_path": old,
            "path": destination, "moved": destination != old,
        })
    return entries


def verify_references(refs):
    missing = []
    for _, target, kind, _ in refs:
        path = ROOT / target
        if kind != "save_target" and not (path.is_file() if path.suffix else path.is_dir()):
            missing.append(target)
    return sorted(set(missing))


def moved_path(path, moves):
    for source, destination in moves:
        if affected(source, path):
            return destination + path[len(source):]
    return path


def create_catalog(entries, refs, files, moves=None):
    assigned = set()
    for entry in entries:
        directory = entry["path"]
        contents = {path: info for path, info in files.items() if affected(directory, path)}
        assigned.update(contents)
        entry["glb_count"] = sum(Path(path).suffix.lower() == ".glb" for path in contents)
        entry["file_count"] = len(contents)
        entry["size_bytes"] = sum(info[0] for info in contents.values())
        entry["size_mb"] = round(entry["size_bytes"] / 1_000_000, 3)
        entry["referenced_by"] = sorted({source for source, target, _, _ in refs if affected(directory, target)})
    checked = {target for _, target, kind, _ in refs if kind != "save_target"}
    checks = {
        "checked_paths": len(checked), "missing_count": 0, "missing_paths": [],
        "archived_directories": sum(entry["classification"] == "experimental" for entry in entries),
        "asset_files_after": len(files),
    }
    if moves is not None:
        checks.update(
            moved_directories=len(moves),
            vacated_original_top_level_directories=sum(len(Path(source).parts) == 2 for source, _ in moves),
            asset_files_before=len(files),
            moved_files=sum(any(affected(destination, path) for _, destination in moves) for path in files),
            files_deleted=0,
        )
    return {
        "directories": entries,
        "verification": checks,
        "loose_files": [
            {"path": path, "size_bytes": files[path][0]} for path in sorted(files.keys() - assigned)
        ],
        "references": [
            {"source": source, "target": target, "kind": kind, "line": line or None}
            for source, target, kind, line in refs
        ],
    }


def catalog_markdown(catalog):
    stats = catalog["verification"]
    lines = [
        "# アセット台帳", "",
        f"入力参照 {stats['checked_paths']} パスを検証し、リンク切れは {stats['missing_count']} 件。",
        f"退避済みフォルダ {stats['archived_directories']} 件。"
        f"台帳の対象ファイルは {stats['asset_files_after']:,} 件です。", "",
        "容量は配下の全ファイルを含む十進 MB です。検証にはビューアー、ツール、"
        "アニメーションパッチャー、現行・旧シーン、確認したビルド入力と文書リンクを含みます。",
        "保存操作で生成されるパスは JSON に記録し、入力の存在チェックから除外しました。", "",
    ]
    tick = chr(96)
    for status, title in LABELS.items():
        entries = [entry for entry in catalog["directories"] if entry["classification"] == status]
        if not entries:
            continue
        lines.extend([
            f"## {title} ({tick}{status}{tick})", "",
            "| 元のフォルダ | 現在のフォルダ | GLB 数 | 容量 MB | 参照元 |",
            "| --- | --- | ---: | ---: | --- |",
        ])
        for entry in entries:
            sources = "<br>".join(f"{tick}{source}{tick}" for source in entry["referenced_by"]) or "—"
            lines.append(
                f"| {tick}{entry['original_path']}{tick} | {tick}{entry['path']}{tick} | "
                f"{entry['glb_count']} | {entry['size_mb']:.3f} | {sources} |"
            )
        lines.append("")
    if catalog["loose_files"]:
        lines.extend(["## 単独ファイル", ""])
        lines.extend(f"- {tick}{entry['path']}{tick}" for entry in catalog["loose_files"])
        lines.append("")
    return "\n".join(lines)


def refresh_entries(refs):
    """現配置を分類し、退避済みフォルダは前回の元パスを引き継ぐ。"""
    previous = json.loads((OUTPUTS / "ASSET_CATALOG.json").read_text(encoding="utf-8"))
    origins = {entry["path"]: entry["original_path"] for entry in previous["directories"]}
    entries = classify(refs)
    for entry in entries:
        if entry["path"] == "outputs/bosses":
            entry["original_path"] = "outputs/browser_gemini_test"
            entry["moved"] = True
    for path in sorted((ROOT / ARCHIVE).glob("*/*")):
        if not path.is_dir():
            continue
        directory = rel(path)
        entries.append({
            "classification": "experimental", "category": path.parent.name,
            "original_path": origins.get(directory, f"outputs/{path.name}"),
            "path": directory, "moved": True,
        })
    return entries


def write_catalog(catalog, mode):
    payloads = {
        "ASSET_CATALOG.json": json.dumps(catalog, ensure_ascii=False, indent=2) + "\n",
        "ASSET_CATALOG.md": catalog_markdown(catalog),
    }
    for name, content in payloads.items():
        with (OUTPUTS / name).open(mode, encoding="utf-8", newline="\n") as stream:
            stream.write(content)


def apply_moves(entries, refs, before, moves):
    destinations = {destination for _, destination in moves}
    if len(destinations) != len(moves):
        raise ValueError("移動先が重複しています")
    for target in CATALOGS | destinations:
        path = ROOT / target
        check_location(path)
        if path.exists():
            raise ValueError(f"移動先または台帳が既に存在します: {path}")

    expected_files = {moved_path(path, moves): info for path, info in before.items()}
    completed = []
    try:
        for source, destination in moves:
            src, dst = ROOT / source, ROOT / destination
            check_location(src)
            check_location(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
            completed.append((src, dst))
        after = inventory()
        after_refs = references()
        expected_refs = sorted((moved_path(source, moves), target, kind, line) for source, target, kind, line in refs)
        if after != expected_files or after_refs != expected_refs or verify_references(after_refs):
            raise ValueError("移動前後のファイルまたは参照の照合に失敗しました")
    except (OSError, ValueError):
        for src, dst in reversed(completed):
            dst.rename(src)
        raise

    catalog = create_catalog(entries, after_refs, after, moves)
    write_catalog(catalog, "x")
    print(f"移動完了 {len(moves)} 件、リンク切れ 0 件、削除 0 件")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--apply", action="store_true", help="移動して台帳を新規作成")
    options.add_argument("--verify", action="store_true", help="現在の参照のみを検証")
    options.add_argument("--refresh", action="store_true", help="現在の配置と参照で台帳を更新")
    args = parser.parse_args()

    before = inventory()
    refs = references()
    missing = verify_references(refs)
    if missing:
        raise SystemExit("リンク切れ:\n" + "\n".join(missing))
    if args.verify:
        count = len({target for _, target, kind, _ in refs if kind != "save_target"})
        print(f"入力 {count} パス、リンク切れ 0 件")
        return
    if args.refresh:
        entries = refresh_entries(refs)
        if any(entry["moved"] and not (ROOT / entry["path"]).is_dir() for entry in entries):
            raise SystemExit("未整理のフォルダが直下にあります")
        catalog = create_catalog(entries, refs, before)
        write_catalog(catalog, "w")
        print(f"台帳更新、リンク切れ 0 件、ファイル {len(before)} 件")
        return
    if any((ROOT / path).exists() for path in CATALOGS):
        raise SystemExit("台帳が作成済みです。現在の参照は --verify で検証できます。")

    entries = classify(refs)
    moves = [(entry["original_path"], entry["path"]) for entry in entries if entry["moved"]]
    for entry in entries:
        print(entry["classification"], entry["original_path"], "->", entry["path"])
    print(f"移動候補 {len(moves)} 件、移動前のリンク切れ 0 件、ファイル {len(before)} 件")
    if args.apply:
        apply_moves(entries, refs, before, moves)


if __name__ == "__main__":
    main()
