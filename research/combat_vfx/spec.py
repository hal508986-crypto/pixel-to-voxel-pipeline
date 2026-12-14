"""宣言的 VFX 仕様ローダ＆スキーマ検証器（未知 schema_version / 欠落時の安全フォールバック付き）。"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import jsonschema

SCHEMA_PATH = Path(__file__).resolve().parent / "schema" / "vfx_schema_v1.json"
SUPPORTED_SCHEMA_VERSION = "1.0"
UNKNOWN_SCHEMA_WARNING = "VFX_UNKNOWN_SCHEMA_FALLBACK"


def make_fallback_spec(reason: str = "unknown_or_missing") -> dict[str, Any]:
    """未知 schema_version またはファイル欠落時の無 VFX 静的フォールバック仕様を返す。"""
    return {
        "fallback": True,
        "warning": UNKNOWN_SCHEMA_WARNING,
        "reason": reason,
        "schema_version": None,
        "asset_id": "",
        "vox_per_meter": 70.0,
        "budget": {
            "max_draw_calls": 8,
            "max_cubes": 3000,
            "max_char_occlusion_ratio": 0.35,
        },
        "events": [],
    }


def _load_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _find_non_finite(obj: Any, path: str = "$") -> list[str]:
    errs: list[str] = []
    if isinstance(obj, float) and not math.isfinite(obj):
        errs.append(f"{path}: non-finite float {obj!r}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            errs.extend(_find_non_finite(item, f"{path}[{i}]"))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            errs.extend(_find_non_finite(v, f"{path}.{k}"))
    return errs


def validate_vfx_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """VFX 仕様 dict を検証し、合否・フォールバック判定・エラー一覧を返す。"""
    if not isinstance(spec, dict):
        return {
            "valid": False,
            "fallback": False,
            "warning": None,
            "errors": ["spec must be a JSON object"],
        }

    if spec.get("fallback") is True:
        return {
            "valid": False,
            "fallback": True,
            "warning": str(spec.get("warning") or UNKNOWN_SCHEMA_WARNING),
            "errors": [f"fallback active: {spec.get('reason', 'unknown')}"],
        }

    sv = spec.get("schema_version")
    if sv != SUPPORTED_SCHEMA_VERSION:
        return {
            "valid": False,
            "fallback": True,
            "warning": UNKNOWN_SCHEMA_WARNING,
            "errors": [f"unsupported schema_version: {sv!r} (expected {SUPPORTED_SCHEMA_VERSION!r})"],
        }

    non_finite = _find_non_finite(spec)
    if non_finite:
        return {
            "valid": False,
            "fallback": False,
            "warning": None,
            "errors": non_finite,
        }

    schema = _load_schema()
    validator = jsonschema.Draft202012Validator(schema)
    errs = [
        f"{'.'.join(str(p) for p in e.absolute_path) or '$'}: {e.message}"
        for e in sorted(validator.iter_errors(spec), key=lambda x: list(x.absolute_path))
    ]

    # 追加意味チェック: start_frame_24 <= end_frame_24, event id 一意性
    seen_ids: set[str] = set()
    for idx, ev in enumerate(spec.get("events", [])):
        if isinstance(ev, dict):
            ev_id = ev.get("id")
            if isinstance(ev_id, str):
                if ev_id in seen_ids:
                    errs.append(f"events[{idx}].id: duplicate event id {ev_id!r}")
                seen_ids.add(ev_id)
            sf = ev.get("start_frame_24")
            ef = ev.get("end_frame_24")
            if isinstance(sf, (int, float)) and isinstance(ef, (int, float)) and sf > ef:
                errs.append(f"events[{idx}]: start_frame_24 ({sf}) > end_frame_24 ({ef})")

    return {
        "valid": len(errs) == 0,
        "fallback": False,
        "warning": None,
        "errors": errs,
    }


def load_vfx_spec(path: str | Path) -> dict[str, Any]:
    """`*.vfx.json` を読み込む。

    ファイル欠落・JSON 破損・未知 `schema_version` 時は例外を投げず、
    `{"fallback": True, "warning": "VFX_UNKNOWN_SCHEMA_FALLBACK", "events": []}`
    形式の無 VFX 静的フォールバックを返す。
    """
    p = Path(path)
    if not p.exists():
        return make_fallback_spec("missing_file")

    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return make_fallback_spec("invalid_json")

    if not isinstance(raw, dict):
        return make_fallback_spec("non_object_json")

    if raw.get("schema_version") != SUPPORTED_SCHEMA_VERSION:
        return make_fallback_spec(f"unknown_schema_version:{raw.get('schema_version')!r}")

    out = copy.deepcopy(raw)
    return out
