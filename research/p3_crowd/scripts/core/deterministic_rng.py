"""P2.1 / P3 クロス言語決定論的乱数・NPC生成器（PCG32 + 整数重み付き抽選）。

Python / JavaScript (BigInt) / C++17 (uint64_t) の3言語で100%ビット単位で同一の
NPC外見定義を生成するための正本実装。浮動小数点演算を一切使用しない。
"""
from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

GENERATOR_VERSION = "npc_gen_p2.1.0_pcg32"
LEGACY_GENERATOR_VERSIONS = ("npc_gen_p2.1.0",)
DEFAULT_STREAM_ID = 0xDA3E39CB94B95BDB
SLOTS_ORDER: Tuple[str, ...] = ("face", "hair", "upper", "lower", "feet", "headwear", "back")
MAX_CONFLICT_ATTEMPTS = 20

_MASK64 = 0xFFFFFFFFFFFFFFFF
_MASK32 = 0xFFFFFFFF
_PCG_MULT = 6364136223846793005


class PCG32:
    """Standard PCG-XSH-RR (64-bit state, 32-bit output)."""

    __slots__ = ("state", "inc")

    def __init__(self, seed: int, stream_id: int = DEFAULT_STREAM_ID) -> None:
        self.state = 0
        self.inc = ((int(stream_id) << 1) | 1) & _MASK64
        self.next_u32()
        self.state = (self.state + (int(seed) & _MASK64)) & _MASK64
        self.next_u32()

    def next_u32(self) -> int:
        oldstate = self.state
        self.state = (oldstate * _PCG_MULT + self.inc) & _MASK64
        xorshifted = (((oldstate >> 18) ^ oldstate) >> 27) & _MASK32
        rot = (oldstate >> 59) & 0x1F
        return ((xorshifted >> rot) | (xorshifted << ((-rot) & 31))) & _MASK32

    def next_bounded(self, bound: int) -> int:
        """Unbiased integer draw in [0, bound) using standard PCG32 rejection."""
        b = int(bound) & _MASK32
        if b <= 1:
            return 0
        threshold = ((1 << 32) - b) % b
        while True:
            r = self.next_u32()
            if r >= threshold:
                return r % b


def _to_int_weight(w: int | float) -> int:
    if isinstance(w, int):
        return max(0, w)
    return max(0, int(round(float(w) * 1000)))


def weighted_choice_map(rng: PCG32, weights_map: Dict[str, int | float]) -> str:
    """ASCIIキー昇順で正規化し、整数重み付き抽選を行う。"""
    keys = sorted(weights_map.keys())
    weights = [_to_int_weight(weights_map[k]) for k in keys]
    total = sum(weights)
    if total <= 0:
        return keys[0]
    pick = rng.next_bounded(total)
    acc = 0
    for k, w in zip(keys, weights):
        acc += w
        if pick < acc:
            return k
    return keys[-1]


def weighted_choice_list(rng: PCG32, items: Sequence[dict]) -> dict:
    """配列順を保ち、整数重み付き抽選を行う。"""
    weights = [_to_int_weight(it["weight"]) for it in items]
    total = sum(weights)
    if total <= 0:
        return items[0]
    pick = rng.next_bounded(total)
    acc = 0
    for it, w in zip(items, weights):
        acc += w
        if pick < acc:
            return it
    return items[-1]


def has_incompatibility(selected: Dict[str, str | None], incompatible_map: Dict[str, set[str]]) -> bool:
    chosen = [aid for aid in selected.values() if aid is not None]
    chosen_set = set(chosen)
    for aid in chosen:
        if chosen_set & incompatible_map.get(aid, set()):
            return True
    return False


def build_incompatible_map(metas: Dict[str, dict]) -> Dict[str, set[str]]:
    """メタデータから対称的な非互換マップを構築する。"""
    imap: Dict[str, set[str]] = {aid: set() for aid in metas}
    for aid, m in metas.items():
        incompat = m.get("conflicts", {}).get("incompatible_assets", [])
        if not incompat:
            incompat = m.get("incompatible_assets", [])
        for other in incompat:
            imap.setdefault(aid, set()).add(other)
            imap.setdefault(other, set()).add(aid)
    return imap


def generate_npc_deterministic(
    seed: int,
    job_id: str | None,
    profiles_cfg: dict,
    harmonies_cfg: dict,
    incompatible_map: Dict[str, set[str]],
    revisions: dict,
) -> dict:
    """Python / JS / C++ 完全一致の決定論的NPC生成関数。"""
    rng = PCG32(seed, DEFAULT_STREAM_ID)

    # 職業指定時は乱数を消費せず、未指定時のみ population_weights から抽選する
    if job_id is not None and job_id != "":
        chosen_job = job_id
    else:
        chosen_job = weighted_choice_map(rng, profiles_cfg["population_weights"])
    profile = profiles_cfg["profiles"][chosen_job]

    selected_parts: Dict[str, str | None] = {}
    conflict_retries = 0
    fallback_applied = False

    for attempt in range(MAX_CONFLICT_ATTEMPTS):
        cand: Dict[str, str | None] = {}
        for slot in SLOTS_ORDER:
            choice = weighted_choice_map(rng, profile["slots"][slot])
            cand[slot] = None if choice == "null" else choice
        if not has_incompatibility(cand, incompatible_map):
            selected_parts = cand
            break
        conflict_retries += 1
        if attempt == MAX_CONFLICT_ATTEMPTS - 1:
            fallback_applied = True
            cand["headwear"] = None
            if has_incompatibility(cand, incompatible_map):
                cand["back"] = None
            selected_parts = cand

    skin = weighted_choice_list(rng, harmonies_cfg["skin_tones"])
    hair = weighted_choice_list(rng, harmonies_cfg["hair_colors"])
    eye = weighted_choice_list(rng, harmonies_cfg["eye_colors"])
    harmony_id = weighted_choice_map(rng, profile["harmonies"])
    harmony = harmonies_cfg["outfit_harmonies"][harmony_id]

    colors = {
        "Skin": skin["hex"],
        "Hair": hair["hex"],
        "Eye": eye["hex"],
        "PrimaryCloth": harmony["PrimaryCloth"],
        "SecondaryCloth": harmony["SecondaryCloth"],
        "Accent": harmony["Accent"],
        "Leather": harmony["Leather"],
        "Metal": harmony["Metal"],
    }

    return {
        "npc_id": f"npc_{seed:05d}",
        "job_id": chosen_job,
        "job_display_name": profile["display_name"],
        "seed": int(seed),
        "generator_version": GENERATOR_VERSION,
        "revisions": revisions,
        "harmony_id": harmony_id,
        "conflict_retries": conflict_retries,
        "fallback_applied": fallback_applied,
        "parts": selected_parts,
        "colors": colors,
    }


def load_npc_descriptor_compat(npc_dict: dict) -> dict:
    """P2旧方式・P2.1新方式の両NPC定義を確定済みパーツID＋配色から安全に復元する。"""
    return {
        "npc_id": npc_dict.get("npc_id", "npc_custom"),
        "job_id": npc_dict.get("job_id", "villager"),
        "seed": int(npc_dict.get("seed", 0)),
        "generator_version": npc_dict.get("generator_version", "legacy_p2"),
        "harmony_id": npc_dict.get("harmony_id", ""),
        "parts": {slot: npc_dict.get("parts", {}).get(slot, None) for slot in SLOTS_ORDER},
        "colors": dict(npc_dict.get("colors", {})),
    }
