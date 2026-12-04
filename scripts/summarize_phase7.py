import json
import pathlib
from PIL import Image

root = pathlib.Path(__file__).resolve().parent.parent
p7 = root / "outputs/renders/phase7"
imgs = [
    Image.open(p7 / "01_quarterview_showcase.png"),
    Image.open(p7 / "04_char1_attack.png"),
    Image.open(p7 / "06_crowd_100.png"),
    Image.open(p7 / "07_crowd_1000_rigged.png"),
]
w, h = 640, 360
sheet = Image.new("RGB", (w * 2 + 12, h * 2 + 12), (18, 22, 30))
coords = [(0, 0), (w + 12, 0), (0, h + 12), (w + 12, h + 12)]
for im, (x, y) in zip(imgs, coords):
    sheet.paste(im.resize((w, h), Image.Resampling.LANCZOS), (x, y))
out = root / "outputs/renders/phase7_cpp_viewer_sheet.png"
sheet.save(out)
print("Saved", out)

data = json.loads((root / "reports/phase7_cpp_benchmark.json").read_text(encoding="utf-8"))
for b in data["benchmarks"]:
    print(
        f"{b['scenario_id']:30s} N={b['instance_count']:4d} DC={b['draw_calls_per_frame']:4d} "
        f"tris={b['triangles_per_frame']:9d} fps={b['avg_fps']:6.1f} 1%low={b['p01_low_fps']:5.1f} "
        f"ms={b['avg_ms']:6.2f} p95={b['p95_ms']:6.2f} ws={b['ram_working_set_mb']:5.1f}MB priv={b['ram_private_mb']:5.1f}MB"
    )
