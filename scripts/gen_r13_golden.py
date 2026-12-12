"""Python参照実装でゴールデン(vgrid+イベント列+期待状態)を作る。C++コアの一致検証(viewer/tests/destructible_core_test.cpp)に使う。

合成ボリューム(複数チャンク・アンカー・材質混在)を使うので、実アセットが無くても再現できる。
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.r13_destructible.fragments import FragmentConfig, build_fragments  # noqa: E402
from scripts.r13_destructible.faces import occupancy_face_set  # noqa: E402
from scripts.r13_destructible.damage import DamageEvent, q4  # noqa: E402
from scripts.r13_destructible.materials import material_ids_by_name  # noqa: E402
from scripts.r13_destructible.vgrid import FLAG_ANCHOR, FLAG_PROTECTED, pack_vgrid  # noqa: E402
from scripts.r13_destructible.volume import MutableVolume  # noqa: E402

M = material_ids_by_name()
OUT = Path(__file__).resolve().parents[1] / "tests" / "data" / "r13"


def synthetic():
    """40x24x28: 石の土台・壁2面・張り出し梁・木の塔・浮島を含む（チャンク境界を跨ぐ）。"""
    vis = np.zeros((40, 24, 28), np.uint8)
    mat = np.zeros_like(vis)
    fl = np.zeros_like(vis)

    def box(x0, x1, y0, y1, z0, z1, v, m):
        vis[x0:x1, y0:y1, z0:z1] = v
        mat[x0:x1, y0:y1, z0:z1] = M[m]
    box(0, 40, 0, 24, 0, 3, 3, "soil")
    box(4, 36, 4, 7, 3, 20, 5, "masonry_stone")      # 長い壁（x=16 境界を跨ぐ）
    box(4, 7, 4, 20, 3, 20, 6, "masonry_stone")      # 直角の壁
    box(7, 30, 4, 7, 20, 22, 7, "roof_tile")         # 壁の上の梁
    box(30, 34, 14, 18, 3, 26, 8, "wood_plank")      # 木の塔
    box(20, 22, 10, 12, 10, 12, 9, "iron")           # 空中の島（初期から浮遊 → 初回判定で落ちる）
    fl[:, :, 0][vis[:, :, 0] > 0] |= FLAG_ANCHOR
    fl[10:12, 4:7, 8:10] |= FLAG_PROTECTED           # 保護マスク
    return vis, mat, fl


PALETTE = [(40 + 13 * i, 200 - 11 * i, 30 + 7 * i) for i in range(16)]  # 1始まりで参照される16色


def face_hash(faces):
    h = 0xCBF29CE484222325
    for k in sorted(faces):
        for b in k.to_bytes(8, "little") + faces[k].to_bytes(4, "little"):
            h = ((h ^ b) * 0x100000001B3) & ((1 << 64) - 1)
    return f"{h:016x}"


def fragment_summary(rec, dims):
    f = build_fragments(rec.detached, rec.detached_payload, dims, 24, FragmentConfig())
    bodies = sorted([[len(b.voxel_idx), len(b.boxes)] for b in f.bodies])
    mass = round(sum(b.mass_kg for b in f.bodies), 6)
    return {"bodies": bodies, "particles": int(f.particle_voxel_count), "mass_kg": mass}


def fragment_summary_raw(comps, pays, dims, cfg):
    f = build_fragments(comps, pays, dims, 24, cfg)
    return {"bodies": sorted([[len(b.voxel_idx), len(b.boxes)] for b in f.bodies]), "particles": int(f.particle_voxel_count),
            "mass_kg": round(sum(b.mass_kg for b in f.bodies), 6)}


def main():
    vis, mat, fl = synthetic()
    vol = MutableVolume(vis, mat, fl)
    (OUT / "synthetic.vgrid").write_bytes(pack_vgrid(vis, mat, fl))
    events = [
        DamageEvent("sphere", (16, 5, 10), 3.0, 400),
        DamageEvent("box", (20, 5, 4), (5, 4, 1), 100000),
        DamageEvent("sphere", (31.5, 16, 6), 2.5, 100000),
        DamageEvent("sphere", (31.5, 16, 6), 1.0, 10),
        DamageEvent("box", (10, 5, 9), (3, 3, 3), 100000),      # 保護マスクを含む
        DamageEvent("sphere", (6, 12, 10), 4.0, 100000),
        DamageEvent("box", (20, 12, 14), (30, 30, 0.5), 100000),   # 壁と塔を水平に全断→上部が大崩落
    ]
    gold = {"dims": list(vol.dims), "initial_hash": vol.state_hash(), "initial_occupied": vol.occupied_count(),
            "events": [], "after_undo_hash": None, "palette": [list(c) for c in PALETTE]}
    f0 = occupancy_face_set(vol.visual, PALETTE)
    gold["faces_initial"] = {"count": len(f0), "hash": face_hash(f0)}
    for e in events:
        rec = vol.step(e, "B")
        # 成分の並びは実装依存なので、サイズ昇順の列と集合ハッシュで比較する。
        sizes = sorted(int(c.size) for c in rec.detached)
        dirty = sorted([list(map(int, c)) for c in rec.dirty_chunks])
        gold["events"].append({
            "kind": 0 if e.kind == "sphere" else 1,
            "c": [q4(v) for v in e.center],
            "ext": [q4(e.extent), 0, 0] if e.kind == "sphere" else [q4(v) for v in e.extent],
            "power": int(e.power),
            "removed": int(rec.removed_by_damage.size), "detached_sizes": sizes,
            "dirty_chunks": dirty, "hash": vol.state_hash(), "occupied": vol.occupied_count(),
            "fragments": fragment_summary(rec, vol.dims),
        })
    f1 = occupancy_face_set(vol.visual, PALETTE)
    gold["faces_final"] = {"count": len(f1), "hash": face_hash(f1)}
    # 大きな屋根相当(40x20x3=2400vox)と、上限超過の多数の小塊を分割規則の照合ケースにする
    dims = (40, 20, 4)
    slab = np.array([x + 40 * (y + 20 * z) for z in range(3) for y in range(20) for x in range(40)], np.int64)
    pay = (np.ones(slab.size, np.uint8), np.full(slab.size, M["masonry_stone"], np.uint8))
    cases = {"slab": fragment_summary_raw([slab], [pay], dims, FragmentConfig(max_cluster_voxels=512))}
    blocks, pays = [], []
    for k in range(10):
        idx = np.array([(k * 6 + x) + 60 * (y + 6 * z) for z in range(4) for y in range(4) for x in range(4)], np.int64)
        blocks.append(idx); pays.append((np.ones(idx.size, np.uint8), np.full(idx.size, M["wood_plank"], np.uint8)))
    cases["blocks_cap4"] = fragment_summary_raw(blocks, pays, (60, 6, 6), FragmentConfig(max_bodies=4))
    gold["fragment_cases"] = cases
    while vol.undo():
        pass
    gold["after_undo_hash"] = vol.state_hash()
    (OUT / "synthetic_golden.json").write_text(json.dumps(gold, indent=1), encoding="utf-8")
    print("events", len(events), "final hash recorded; undo hash == initial:", gold["after_undo_hash"] == gold["initial_hash"])


if __name__ == "__main__" and "--crate" not in sys.argv:
    main()


def build_crate_fixture():
    """実パイプライン(Froxel)で crate を出力し、サイドカー一式を tests/data/r13 に置く（C++サイドカー検証用）。"""
    import tempfile
    from scripts.srpg_harbor_town_art import COLORS, PALETTE
    from scripts.r13_destructible.sidecar import build_sidecar
    from tests.r13_fixtures import crate_grid, export_asset
    with tempfile.TemporaryDirectory() as tmp:
        g = crate_grid()
        glb, vox = export_asset(Path(tmp), "crate", g)
        import shutil
        shutil.copyfile(glb, OUT / "crate.glb")
        shutil.copyfile(vox, OUT / "crate.vox")
        build_sidecar("crate", g, PALETTE, list(COLORS.keys()), OUT / "crate.glb", OUT / "crate.vox", 24, 0)


if __name__ == "__main__" and "--crate" in sys.argv:
    build_crate_fixture()
