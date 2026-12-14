"""V0/V1/V3/V5 ボクセル戦闘 VFX 品質ゲート。"""
from __future__ import annotations

import math
from typing import Any, Callable, Sequence

from .box16 import Box16, check_vfx_stream_invariants, crossed_hits
from .spec import validate_vfx_spec

DEFAULT_VPM = 70.0
DEFAULT_BUDGET = {
    "max_draw_calls": 8,
    "max_cubes": 3000,
    "max_char_occlusion_ratio": 0.35,
}


def _find_non_finite(obj: Any, path: str = "$") -> list[str]:
    out: list[str] = []
    if isinstance(obj, float) and not math.isfinite(obj):
        out.append(f"{path}={obj!r}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            out.extend(_find_non_finite(item, f"{path}[{i}]"))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out.extend(_find_non_finite(v, f"{path}.{k}"))
    return out


def check_v0_structure(
    spec: dict[str, Any],
    *,
    expected_vpm: float = DEFAULT_VPM,
    sample_sizes_m: list[float] | None = None,
) -> dict[str, Any]:
    """V0: スキーマ準拠・未知版フォールバック検知・k/70m 量子化・NaN/Inf ゼロを検査する。"""
    failures: list[str] = []
    val = validate_vfx_spec(spec)
    if val["fallback"]:
        failures.append(f"V0_UNKNOWN_SCHEMA_FALLBACK:{val['warning']}")
    elif not val["valid"]:
        for err in val["errors"]:
            failures.append(f"V0_SCHEMA_INVALID:{err}")

    non_fin = _find_non_finite(spec)
    if non_fin:
        failures.append(f"V0_NON_FINITE:{','.join(non_fin[:4])}")

    vpm = spec.get("vox_per_meter")
    if not isinstance(vpm, (int, float)) or isinstance(vpm, bool) or not math.isfinite(float(vpm)):
        failures.append("V0_INVALID_VPM")
    elif abs(float(vpm) - expected_vpm) > 1e-4:
        failures.append(f"V0_VPM_MISMATCH:{vpm}!={expected_vpm}")

    vox_int_keys = (
        "quantize_step_vox",
        "tail_lod_step_vox",
        "thickness_vox",
        "radius_vox",
        "max_radius_vox",
        "length_vox",
        "ring_radius_vox",
    )
    for idx, ev in enumerate(spec.get("events", [])):
        if not isinstance(ev, dict):
            continue
        for k in vox_int_keys:
            if k in ev:
                v = ev[k]
                if isinstance(v, bool) or not isinstance(v, int) or v < 1:
                    failures.append(f"V0_NON_QUANTIZED:events[{idx}].{k}={v!r}")

    if sample_sizes_m is not None:
        for idx, sz in enumerate(sample_sizes_m):
            if not isinstance(sz, (int, float)) or isinstance(sz, bool) or not math.isfinite(float(sz)):
                failures.append(f"V0_NON_FINITE_METRIC:sample_sizes_m[{idx}]")
                continue
            vox_units = float(sz) * expected_vpm
            if abs(vox_units - round(vox_units)) > 1e-3 or float(sz) <= 0.0:
                failures.append(f"V0_NON_QUANTIZED_METRIC:size_m={sz:.6f} (vox={vox_units:.4f})")

    return {
        "passed": len(failures) == 0,
        "fallback_detected": bool(val["fallback"]),
        "failures": failures,
    }


def check_v1_geometry(
    sweep: dict[str, Any],
    *,
    max_jump_ratio: float = 4.0,
    min_blade_len_m: float = 0.05,
) -> dict[str, Any]:
    """V1: スイープ軌跡の jump_ratio <= 4.0・先端/根元距離正・NaN ゼロを検査する。"""
    failures: list[str] = []
    non_fin = _find_non_finite(sweep)
    if non_fin:
        failures.append(f"V1_NON_FINITE:{','.join(non_fin[:4])}")

    times = sweep.get("times", [])
    tips = sweep.get("tip", [])
    bases = sweep.get("base", [])
    if len(times) < 2 or len(tips) != len(times) or len(bases) != len(times):
        failures.append("V1_INVALID_SAMPLE_LENGTHS")
    else:
        for i in range(len(times) - 1):
            if float(times[i + 1]) <= float(times[i]):
                failures.append(f"V1_NON_MONOTONIC_TIMES:idx={i}")
                break

        min_dist = float("inf")
        for b, p in zip(bases, tips):
            dx = float(p[0]) - float(b[0])
            dy = float(p[1]) - float(b[1])
            dz = float(p[2]) - float(b[2])
            d = math.sqrt(dx * dx + dy * dy + dz * dz)
            if d < min_dist:
                min_dist = d
        if not math.isfinite(min_dist) or min_dist < min_blade_len_m:
            failures.append(f"V1_ZERO_BLADE_DISTANCE:{min_dist:.6f}<{min_blade_len_m}")

    jr = sweep.get("jump_ratio")
    if not isinstance(jr, (int, float)) or isinstance(jr, bool) or not math.isfinite(float(jr)):
        failures.append("V1_INVALID_JUMP_RATIO")
    elif float(jr) > max_jump_ratio:
        failures.append(f"V1_HIGH_JUMP_RATIO:{jr:.4f}>{max_jump_ratio}")

    return {
        "passed": len(failures) == 0,
        "jump_ratio": jr,
        "failures": failures,
    }


def check_v3_temporal(
    spec: dict[str, Any],
    sweeps_by_clip: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """V3: イベントの trigger_frame_24 がクリップ長内に収まり、SweepRibbon 窓が速度ゲート区間と重なるか検査する。"""
    failures: list[str] = []
    for idx, ev in enumerate(spec.get("events", [])):
        if not isinstance(ev, dict):
            continue
        clip = ev.get("clip", "")
        sw = sweeps_by_clip.get(clip)
        if sw is None:
            failures.append(f"V3_MISSING_SWEEP:events[{idx}].clip={clip!r}")
            continue

        dur_s = float(sw.get("duration", 0.0))
        max_f24 = dur_s * 24.0
        trig = ev.get("trigger_frame_24")
        if not isinstance(trig, (int, float)) or isinstance(trig, bool) or not math.isfinite(float(trig)):
            failures.append(f"V3_INVALID_TRIGGER:events[{idx}]")
            continue
        if float(trig) < 0.0 or float(trig) > max_f24 + 1e-4:
            failures.append(f"V3_TRIGGER_OUT_OF_RANGE:{clip}@f{trig}>{max_f24:.2f}")

        kind = ev.get("kind")
        if kind in ("SweepRibbon", "ThrustLine", "LimbSmear", "ArrowTrail", "DrawGather", "GuardSpark"):
            sf = ev.get("start_frame_24")
            ef = ev.get("end_frame_24")
            has_explicit_window = isinstance(sf, (int, float)) and isinstance(ef, (int, float))
            if has_explicit_window:
                w0_f, w1_f = float(sf), float(ef)
            elif kind in ("SweepRibbon", "ThrustLine", "LimbSmear", "ArrowTrail"):
                tw_s = float(ev.get("trail_window_s", 0.095))
                w1_f = float(trig)
                w0_f = max(0.0, w1_f - tw_s * 24.0)
            else:
                w0_f, w1_f = float(trig), float(trig)

            if w0_f < 0.0 or w1_f > max_f24 + 1e-4 or w0_f > w1_f:
                failures.append(f"V3_WINDOW_OUT_OF_RANGE:{clip}[{w0_f:.2f},{w1_f:.2f}]/{max_f24:.2f}")
                continue

            if kind in ("SweepRibbon", "ThrustLine", "LimbSmear", "ArrowTrail"):
                w0_t, w1_t = w0_f / 24.0, w1_f / 24.0
                times = sw.get("times", [])
                gates = sw.get("active_gate", [])
                overlaps = any(
                    bool(g) and (w0_t - 1e-4 <= float(t) <= w1_t + 1e-4)
                    for t, g in zip(times, gates)
                )
                if not overlaps:
                    failures.append(f"V3_SWEEP_NO_ACTIVE_OVERLAP:{clip}[{w0_f:.2f},{w1_f:.2f}]")

    return {
        "passed": len(failures) == 0,
        "failures": failures,
    }


def check_v5_runtime(
    metrics: dict[str, Any],
    *,
    budget: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """V5: DC <= 8・セル数 <= max_cubes(3000)・遮蔽率 <= 0.35・spurious_vfx_ink_px == 0 を検査する。"""
    b = dict(DEFAULT_BUDGET)
    if budget:
        b.update(budget)

    failures: list[str] = []
    non_fin = _find_non_finite(metrics)
    if non_fin:
        failures.append(f"V5_NON_FINITE:{','.join(non_fin[:4])}")

    dc = metrics.get("vfx_draw_calls", 999)
    cubes = metrics.get("vfx_cube_count", 999999)
    occ = metrics.get("char_occlusion_ratio", 1.0)
    ink = metrics.get("spurious_vfx_ink_px", -1)

    if int(dc) > int(b["max_draw_calls"]):
        failures.append(f"V5_DRAW_CALL_EXCEEDED:{dc}>{b['max_draw_calls']}")
    if int(cubes) > int(b["max_cubes"]):
        failures.append(f"V5_CUBE_BUDGET_EXCEEDED:{cubes}>{b['max_cubes']}")
    if float(occ) > float(b["max_char_occlusion_ratio"]):
        failures.append(f"V5_OCCLUSION_EXCEEDED:{occ:.4f}>{b['max_char_occlusion_ratio']}")
    if int(ink) != 0:
        failures.append(f"V5_SPURIOUS_INK:{ink}!=0")

    return {
        "passed": len(failures) == 0,
        "failures": failures,
    }


def evaluate_vfx_gate(
    *,
    spec: dict[str, Any] | None = None,
    sweeps_by_clip: dict[str, dict[str, Any]] | None = None,
    metrics_list: list[dict[str, Any]] | None = None,
    sample_sizes_m: list[float] | None = None,
) -> dict[str, Any]:
    """V0/V1/V3/V5 の統合ゲート評価を実行する。"""
    stages: dict[str, Any] = {}
    all_failures: list[str] = []

    budget = DEFAULT_BUDGET
    if spec is not None:
        v0 = check_v0_structure(spec, sample_sizes_m=sample_sizes_m)
        stages["V0"] = v0
        all_failures.extend(v0["failures"])
        if isinstance(spec.get("budget"), dict):
            budget = spec["budget"]

    if sweeps_by_clip is not None:
        v1_failures: list[str] = []
        v1_per_clip: dict[str, Any] = {}
        for cname, sw in sweeps_by_clip.items():
            res = check_v1_geometry(sw)
            v1_per_clip[cname] = res
            for f in res["failures"]:
                v1_failures.append(f"{cname}:{f}")
        stages["V1"] = {"passed": len(v1_failures) == 0, "per_clip": v1_per_clip, "failures": v1_failures}
        all_failures.extend(v1_failures)

        if spec is not None and not spec.get("fallback"):
            v3 = check_v3_temporal(spec, sweeps_by_clip)
            stages["V3"] = v3
            all_failures.extend(v3["failures"])

    if metrics_list is not None:
        v5_failures: list[str] = []
        v5_cases: list[dict[str, Any]] = []
        for idx, m in enumerate(metrics_list):
            tag = str(m.get("tag") or m.get("clip") or f"case_{idx}")
            res = check_v5_runtime(m, budget=budget)
            v5_cases.append({"tag": tag, **res})
            for f in res["failures"]:
                v5_failures.append(f"{tag}:{f}")
        stages["V5"] = {"passed": len(v5_failures) == 0, "cases": v5_cases, "failures": v5_failures}
        all_failures.extend(v5_failures)

    return {
        "passed": len(all_failures) == 0,
        "failures": all_failures,
        "stages": stages,
    }


def check_v3_stream_and_hits(
    sample_fn: Callable[[float], Sequence[Box16]],
    *,
    end_frame_24: float = 72.0,
    hz: float = 96.0,
    max_cubes: int = 3000,
    max_buckets: int = 8,
    tile_hits: Sequence[tuple[float, int, int]] | None = None,
    expected_tile_count: int | None = None,
) -> dict[str, Any]:
    """V3拡張: 96Hz 二重サンプリング決定論・始終点残留ゼロ・`(prev, cur]` タイル判定漏れゼロを検査する。"""
    rep = check_vfx_stream_invariants(
        sample_fn,
        end_frame_24=end_frame_24,
        hz=hz,
        max_cubes=max_cubes,
        max_buckets=max_buckets,
        require_clean_recovery=True,
    )
    failures = list(rep["failures"])

    if tile_hits is not None:
        seen_tiles: set[tuple[int, int]] = set()
        total_fired = 0
        steps = max(1, int(math.ceil(end_frame_24)))
        for f in range(steps):
            fired = crossed_hits(tile_hits, float(f), float(f + 1), quarter_turns=0)
            total_fired += len(fired)
            for _hf, dx, dz in fired:
                seen_tiles.add((dx, dz))
        if expected_tile_count is not None and len(seen_tiles) != expected_tile_count:
            failures.append(f"V3_TILE_COUNT_MISMATCH:{len(seen_tiles)}!={expected_tile_count}")
        if total_fired != len(tile_hits):
            failures.append(f"V3_TILE_TRIGGER_LEAK:{total_fired}!={len(tile_hits)}")
        if crossed_hits(tile_hits, end_frame_24, 0.0, quarter_turns=0):
            failures.append("V3_REWIND_TRIGGERED_HIT")

    return {
        "passed": len(failures) == 0,
        "steps_checked": rep["steps_checked"],
        "peak_cubes": rep["peak_cubes"],
        "peak_frame_24": rep["peak_frame_24"],
        "peak_buckets": rep["peak_buckets"],
        "failures": failures,
    }
