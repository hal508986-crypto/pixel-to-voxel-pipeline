"""共通 3 頭身戦闘モーションコア（隔離研究モジュール）。

- 解析 2-bone IK（極ベクトル・前フレーム法線継承・手首ワールド回転保持）
- 3 頭身両手持ちの胸貫通回避ブラッシュアップ（水平前方押し出し＋関節オフセット＋2-bone IK）
- 強攻撃振りかぶり強化エンベロープ（接触・ヒットストップ・回収を無変更で保持）
- 96Hz サブフレーム回帰検証（把持残差・床クリアランス・ボクセル体積貫通・スイング弧角）
"""
from __future__ import annotations

from .brushup import PRESETS, BrushupConfig, run_brushup
from .glb_rig import ARM_BONES, SIDES, VOX_PER_METER, BodyVolume, RigGLB
from .ik import TwoBoneResult, mat3_to_quat, quat_to_mat3, rot_between, solve_arm_two_bone
from .qd_search import ArcherDrawParams, run_qd_motion_explore
from .verify import compare_models, verify_model
from .windup import HeavyWindupConfig, run_heavy_windup

__all__ = [
    "ARM_BONES",
    "SIDES",
    "VOX_PER_METER",
    "RigGLB",
    "BodyVolume",
    "TwoBoneResult",
    "mat3_to_quat",
    "quat_to_mat3",
    "rot_between",
    "solve_arm_two_bone",
    "BrushupConfig",
    "PRESETS",
    "run_brushup",
    "HeavyWindupConfig",
    "run_heavy_windup",
    "ArcherDrawParams",
    "run_qd_motion_explore",
    "verify_model",
    "compare_models",
]
