"""E8.3 editor's compatibility-preserving weather v1 document operations."""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path


STATE_FIELDS = {
    "rain": (0.0, 1.0, "雨"),
    "snow": (0.0, 1.0, "雪"),
    "fog": (0.0, 1.0, "霧"),
    "wind_speed": (0.0, 8.0, "風速 (m/s)"),
    "wind_yaw": (-360.0, 360.0, "風向 (°)"),
    "temperature_c": (-80.0, 60.0, "気温 (°C)"),
}
ENVIRONMENTS = ("outdoor", "indoor", "cave")


@dataclass
class EnvironmentDocuments:
    preset_path: Path
    preset: dict
    weather_path: Path
    weather: dict


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"JSONを読めません: {path}\n{exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"JSONの最上位はオブジェクトである必要があります: {path}")
    return value


def load_documents(preset_path: str | Path) -> EnvironmentDocuments:
    """E8.1 preset v1 と参照 weather v1 を読み込む。"""
    path = Path(preset_path).resolve()
    preset = _read_json(path)
    weather_binding = preset.get("weather")
    if (
        preset.get("schema_version") != 1
        or preset.get("envfx_asset_schema_version") != 1
        or not isinstance(weather_binding, dict)
        or weather_binding.get("schema_version") != 1
        or not isinstance(weather_binding.get("file"), str)
        or not weather_binding["file"].strip()
    ):
        raise ValueError("E8.1 preset v1 と weather v1 の参照を確認してください。")
    weather_path = Path(weather_binding["file"])
    if not weather_path.is_absolute():
        weather_path = path.parent / weather_path
    weather_path = weather_path.resolve()
    weather = _read_json(weather_path)
    if weather.get("schema_version") != 1:
        raise ValueError(f"weather v1 ではありません: {weather_path}")
    return EnvironmentDocuments(path, preset, weather_path, weather)


def state_values(weather: dict, reference) -> dict[str, float]:
    """weather v1 のobject/named presetから編集欄の値を得る。"""
    if isinstance(reference, str):
        named = weather.get("presets")
        if not isinstance(named, dict) or reference not in named:
            raise ValueError(f"weather preset が見つかりません: {reference}")
        reference = named[reference]
    if not isinstance(reference, dict):
        raise ValueError("weather state は object または named preset である必要があります。")
    return {key: float(reference.get(key, 0.0)) for key in STATE_FIELDS}


def format_number(value: float) -> str:
    """浮動小数を、同じ値へ戻せる最短表記にする。"""
    return repr(float(value))


def apply_initial_form(
    original_weather: dict,
    working_weather: dict,
    environment: str,
    entered_values: dict[str, float],
) -> dict:
    """初期値フォームを原本と比較し、遷移編集を保って作業値へ反映する。"""
    result = copy.deepcopy(working_weather)
    if "initial" in original_weather:
        result["initial"] = copy.deepcopy(original_weather["initial"])
        baseline = state_values(original_weather, original_weather["initial"])
    else:
        result.pop("initial", None)
        baseline = {key: 0.0 for key in STATE_FIELDS}
    updates = {
        key: checked_number(key, value)
        for key, value in entered_values.items()
        if checked_number(key, value) != baseline.get(key, 0.0)
    }
    return apply_weather_edits(
        result,
        environment=environment,
        initial_updates=updates,
    )


def checked_number(key: str, value) -> float:
    low, high, label = STATE_FIELDS[key]
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}は数値で入力してください。") from exc
    if not math.isfinite(number) or number < low or number > high:
        raise ValueError(f"{label}は {low:g} から {high:g} の範囲で入力してください。")
    return number


def _editable_state(weather: dict, reference) -> dict:
    if isinstance(reference, str):
        named = weather.get("presets")
        if not isinstance(named, dict) or reference not in named:
            raise ValueError(f"weather preset が見つかりません: {reference}")
        return copy.deepcopy(named[reference])
    if not isinstance(reference, dict):
        raise ValueError("weather state は object または named preset である必要があります。")
    return copy.deepcopy(reference)


def apply_weather_edits(
    weather: dict,
    *,
    environment: str | None = None,
    initial_updates: dict | None = None,
    transition_index: int | None = None,
    transition_updates: dict | None = None,
) -> dict:
    """指定項目だけを変更し、weather v1 の他の値・列を保持する。"""
    result = copy.deepcopy(weather)
    if environment is not None:
        if environment not in ENVIRONMENTS:
            raise ValueError("環境区分は outdoor / indoor / cave から選択してください。")
        result["environment"] = environment
    if initial_updates:
        initial = _editable_state(result, result.get("initial"))
        for key, value in initial_updates.items():
            if key not in STATE_FIELDS:
                raise ValueError(f"編集対象外の天候項目です: {key}")
            initial[key] = checked_number(key, value)
        result["initial"] = initial
    if transition_updates:
        transitions = result.get("transitions")
        if not isinstance(transitions, list) or transition_index is None or not 0 <= transition_index < len(transitions):
            raise ValueError("編集する既存遷移を選択してください。")
        transition = copy.deepcopy(transitions[transition_index])
        for key in ("time", "duration"):
            if key in transition_updates:
                try:
                    number = float(transition_updates[key])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"遷移の{key}は数値で入力してください。") from exc
                if not math.isfinite(number) or number < 0:
                    raise ValueError(f"遷移の{key}は0以上で入力してください。")
                transition[key] = number
        state_updates = transition_updates.get("state", {})
        if state_updates:
            target = _editable_state(result, transition.get("target"))
            for key, value in state_updates.items():
                if key not in STATE_FIELDS:
                    raise ValueError(f"編集対象外の天候項目です: {key}")
                target[key] = checked_number(key, value)
            transition["target"] = target
        transitions[transition_index] = transition
        result["transitions"] = transitions
    return result


def append_transition(weather: dict, *, time_sec: float, duration_sec: float) -> dict:
    """初期stateを遷移先にしたweather v1の基本遷移を末尾へ追加する。"""
    try:
        time_value = float(time_sec)
        duration_value = float(duration_sec)
    except (TypeError, ValueError) as exc:
        raise ValueError("遷移時刻と遷移時間は数値で入力してください。") from exc
    if not math.isfinite(time_value) or time_value < 0:
        raise ValueError("遷移時刻は0以上で入力してください。")
    if not math.isfinite(duration_value) or duration_value < 0:
        raise ValueError("遷移時間は0以上で入力してください。")
    result = copy.deepcopy(weather)
    transitions = result.setdefault("transitions", [])
    if not isinstance(transitions, list):
        raise ValueError("weather.transitions は配列ではありません。")
    previous_time = float(transitions[-1].get("time", -1)) if transitions else -1
    if time_value <= previous_time:
        raise ValueError(f"遷移時刻は既存の最後の時刻 ({previous_time:g}秒) より後にしてください。")
    target = _editable_state(result, result.get("initial"))
    transitions.append({"time": time_value, "duration": duration_value, "target": target})
    return result


def _json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def save_bundle(preset: dict, weather: dict, output_dir: str | Path, base_name: str) -> tuple[Path, Path]:
    """明示ディレクトリに新規のpreset/weather pairを作る。既存ファイルは拒否する。"""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", base_name):
        raise ValueError("出力名には英数字・ピリオド・ハイフン・アンダースコアを使ってください。")
    directory = Path(output_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    preset_path = directory / f"{base_name}.envpreset.json"
    weather_path = directory / f"{base_name}.weather.json"
    if preset_path.exists() or weather_path.exists():
        raise FileExistsError("出力先に同名ファイルがあります。別の出力名を指定してください。")
    new_preset = copy.deepcopy(preset)
    binding = new_preset.get("weather")
    if not isinstance(binding, dict):
        raise ValueError("preset の weather 参照が不正です。")
    binding["file"] = weather_path.name
    created_weather = False
    try:
        with weather_path.open("xb") as handle:
            handle.write(_json_bytes(weather))
        created_weather = True
        with preset_path.open("xb") as handle:
            handle.write(_json_bytes(new_preset))
    except OSError:
        if created_weather:
            weather_path.unlink(missing_ok=True)
        raise
    return preset_path, weather_path


def document_fingerprint(weather: dict) -> str:
    return json.dumps(weather, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
