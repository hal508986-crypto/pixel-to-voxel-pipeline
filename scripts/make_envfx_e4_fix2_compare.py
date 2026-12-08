"""E4 第2回検品の修正前後比較（OFF | 修正前 | 修正後）を outputs/envfx/e4_fix2/compare/ へ作る。

修正前は outputs/envfx/e4_fix2/before/（修正前の e4_review）、修正後は outputs/envfx/e4_fix2/after/
（scripts/capture_envfx_e4_review.py --out-dir で撮影）を読む。index.md は UTF-8 で書く。
"""

from pathlib import Path

from PIL import Image, ImageDraw

from envfx_schema import ROOT

BASE = ROOT / "outputs/envfx/e4_fix2"
# (出力名, 説明, OFF, 修正前, 修正後, 切り出し範囲 or None)
ITEMS = (
    ("midrange_ortho18", "実マップ ortho 18（中距離）", "F_zoom_ortho18.0", None, None),
    ("midrange_ortho23", "実マップ ortho 23（中距離）", "F_zoom_ortho23.0", None, None),
    ("overview_ortho25", "実マップ全景 ortho 25", "D_field_overview", None, None),
    ("connections_ortho24", "固定接続シーン ortho 24（輪郭線あり）", "A_connections_day", None, None),
    ("near_river_cross", "十字路の近景（ortho 4）", "B_near_river_cross", (400, 250, 900, 520), None),
    ("near_lake_shore", "湖岸の近景（ortho 3）", "B_near_lake_shore", (300, 200, 1000, 560), None),
    ("near_waterfall", "滝の近景（ortho 3）", "B_near_waterfall", (500, 180, 880, 460), None),
    ("step_quarter", "川と湖の段差・既定の quarter-view（ortho 1.6）", "E_step_quarter", None, None),
    ("cave_ortho24", "洞窟 mood・固定接続シーン ortho 24", "A_connections_cave", None, None),
    ("topdown_river_cross", "十字路の真上近景（ortho 2.4）", "G_topdown_river_cross_forward", None, None),
)


def find(folder, stem, state):
    names = {
        "off": (f"{stem}_off.png", f"{stem}_off_outline.png"),
        "on": (f"{stem}.png", f"{stem}_medium.png", f"{stem}_on.png", f"{stem}_on_outline.png",
               f"{stem}/frame_000000.png"),
    }[state]
    for name in names:
        if (folder / name).is_file():
            return folder / name
    raise FileNotFoundError(f"{folder}: {stem} {state}")


def label(image, text):
    ImageDraw.Draw(image).text((6, 4), text, fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    return image


def main():
    out = BASE / "compare"
    out.mkdir(parents=True, exist_ok=True)
    lines = ["# E4 第2回検品の修正前後比較", "",
             "各画像は左から OFF | 修正前 | 修正後（真上の連番は OFF なし）。固定時刻 `--envfx-time 0.75`、品質 medium、同一カメラ。"
             "自動生成（`scripts/make_envfx_e4_fix2_compare.py`）。", ""]
    for name, text, stem, box, _ in ITEMS:
        stem_off = stem
        panels = []
        for tag, folder, state in (("OFF", BASE / "before", "off"), ("BEFORE", BASE / "before", "on"),
                                   ("AFTER", BASE / "after", "on")):
            try:
                image = Image.open(find(folder, stem_off, state)).convert("RGB")
            except FileNotFoundError:
                continue  # 真上の連番には OFF 画像がない
            if box:
                image = image.crop(box)
            panels.append(label(image, tag))
        sheet = Image.new("RGB", (sum(p.width for p in panels), panels[0].height))
        x = 0
        for panel in panels:
            sheet.paste(panel, (x, 0))
            x += panel.width
        sheet.save(out / f"{name}.png")
        lines.append(f"- [{text}]({name}.png)")
    (out / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"compare: {len(ITEMS)} sheets in {out}")


if __name__ == "__main__":
    main()
