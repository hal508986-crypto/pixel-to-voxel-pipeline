"""configs/destructible_materials_v1.json から C++ 用の材質表ヘッダを生成する（Python/C++ の正本は JSON）。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "viewer" / "src" / "destructible_materials_gen.h"


def render() -> str:
    mats = json.loads((ROOT / "configs" / "destructible_materials_v1.json").read_text(encoding="utf-8"))["materials"]
    rows = [f'    {{{m["id"]}, {min(int(m["durability"]), 65535)}, {int(m["density"])}, '
            f'{"true" if m["destructible"] else "false"}, {int(m["max_cantilever"])}}},  // {m["name"]}' for m in mats]
    return ("// 自動生成: scripts/gen_r13_materials_header.py （編集禁止。正本は configs/destructible_materials_v1.json）\n"
            "#pragma once\n#include <cstdint>\nnamespace r13 {\n"
            "struct MaterialRow { int id; int durability; int density; bool destructible; int maxCantilever; };\n"
            f"static const MaterialRow kMaterialRows[] = {{\n" + "\n".join(rows) + "\n};\n"
            f"static const int kMaterialRowCount = {len(mats)};\n}}  // namespace r13\n")


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        sys.exit(0 if OUT.exists() and OUT.read_text(encoding="utf-8").replace("\r\n", "\n") == text else 1)
    OUT.write_text(text, encoding="utf-8", newline="\n")
