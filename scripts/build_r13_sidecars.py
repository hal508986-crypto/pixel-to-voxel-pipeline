"""既存の港町v3アセット(GLB+生成時.vox)から R13 破壊サイドカーを作る。GLBは無変更でコピーのみ。

例: python scripts/build_r13_sidecars.py --src-root <outputs/srpg_harbor_town_v3> --out-dir outputs/r13_assets --assets crate,barrel
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.procedural_terrain import ZQ  # noqa: E402
from scripts.r13_destructible.sidecar import SidecarRejected, build_sidecar  # noqa: E402
from scripts.srpg_harbor_town_art import COLORS  # noqa: E402
from scripts.vox_io import read_vox  # noqa: E402

TILE = 24


def top_z_for(asset: str, grid) -> float:
    if asset.startswith("terrain"):
        return ZQ
    return grid.shape[2] if asset == "pier" else 0


def run(src_root: Path, out_dir: Path, assets) -> list:
    out_dir.mkdir(parents=True, exist_ok=True)
    names, report = list(COLORS.keys()), []
    for a in assets:
        glb_src, vox_src = src_root / "glb" / f"{a}.glb", src_root / "vox" / f"{a}.vox"
        grid, palette, _ = read_vox(vox_src)
        palette = list(COLORS.values())  # 港町の正式パレット（vox側は255枠の灰色埋めを含むため）
        glb, vox = out_dir / glb_src.name, out_dir / vox_src.name
        shutil.copyfile(glb_src, glb)
        shutil.copyfile(vox_src, vox)
        if hashlib.sha256(glb.read_bytes()).digest() != hashlib.sha256(glb_src.read_bytes()).digest():
            raise RuntimeError("GLBコピーのハッシュ不一致")
        try:
            js = build_sidecar(a, grid, palette, names, glb, vox, TILE, top_z_for(a, grid))
            report.append({"asset": a, "status": "exact", "sidecar": js.name,
                           "faces": json.loads(js.read_text(encoding="utf-8"))["verification"]["expected"]})
        except SidecarRejected as e:
            report.append({"asset": a, "status": "rejected_static", "reason": str(e)})
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src-root", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--assets", default="crate,barrel,lamp,cottage_s,cottage_l,chapel,lighthouse,pier")
    a = ap.parse_args()
    print(json.dumps(run(a.src_root, a.out_dir, a.assets.split(",")), indent=2, ensure_ascii=False))
