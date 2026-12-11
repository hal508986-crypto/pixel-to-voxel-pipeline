# Reference Research & Design Principles for 3-Head-Tall Voxel Dash

## 1. License & Usage Compliance
| Source | URL | License | Usage Policy |
|---|---|---|---|
| **Veloren** (`run.rs`, Devblog 13) | https://github.com/veloren/veloren/blob/master/voxygen/anim/src/character/run.rs <br> https://veloren.net/blog/devblog-13/ | GPLv3 | **Concepts & math principles only.** No GPLv3 code copied or adapted verbatim. |
| **KayKit Character Pack Adventures 1.0** (`Knight.glb`) | https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0 | CC0 (Public Domain) | Analyzed `Running_A` and `Running_B` keyframes/trajectories as stylized reference. |
| **animated-asset-skill** | https://github.com/rehan-remade/animated-asset-skill | MIT | Studied retargeting, chibi proportion, and floor-clamp guards. |
| **Animation Mentor** (Jason Martinsen) | https://www.animationmentor.com/blog/animating-dynamic-run-cycles/ | Educational Article | Applied 5-stage workflow (Blocking → Mirroring → Breakdown → Splining → Polish). |
| **Foot Locking & Cleanup** (Holden / Kovar / UE5) | https://theorangeduck.com/page/inverse-kinematics-foot-locking <br> https://research.cs.wisc.edu/graphics/Gallery/kovar.vol/Cleanup/ <br> https://dev.epicgames.com/documentation/unreal-engine/pose-warping-in-unreal-engine | Technical Articles / Docs | Applied soft knee-extension limits, smooth contact blending, and ±20% stride/speed matching. |

All 5 external references were retrieved and verified (HTTP 200).

---

## 2. Quantitative Reference Analysis: KayKit `Knight.glb`
Analyzed directly from `exp_v2/refs/kaykit/addons/kaykit_character_pack_adventures/Characters/gltf/Knight.glb` (24-sample evaluation):

| Metric | `Running_A` (Dynamic Sprint) | `Running_B` (Natural Run) | Implication for `voxel_base3h_ref` |
|---|---|---|---|
| **Cycle Duration** | `0.8000 s` | `1.0667 s` | Fast sprint (~0.60–0.75s) vs natural run (~0.75–0.92s) |
| **Chest Forward Pitch** | `29.0°` (`[28.6°, 29.7°]`) | `11.2°` (`[10.6°, 11.8°]`) | Distinct acting: subtle lean (~10–14°) for Natural Run vs strong lean (~22–30°) for Sprint/Dash |
| **Head Forward Pitch (World)** | `14.2°` (`[13.9°, 14.7°]`, ±0.4° var) | `11.4°` (`[11.0°, 11.8°]`, ±0.4° var) | **Critical**: Head counter-rotates backward relative to spine so world pitch stays steady & gazes forward! |
| **Chest Yaw Counter-Twist** | `±16.8°` | `±15.0°` | Pelvis & Spine/Chest must counter-rotate to drive arm swing and silhouette readability |
| **Hips Vertical Travel** | `0.153 m` | `0.079 m` | Natural run suppresses vertical bob; Sprint/Stylized Dash uses crisp Down→Push-off→Flight arc |
| **Stance Knee Flexion** | `0.2°` (reach) → `23–47°` (cushion) → `73°` (push-off) | `25.3°` → `51°` | Cushion knee on Down phase; never lock knee rigid during mid-stance |
| **Swing Knee Recovery Tuck** | **`145.1°`** | **`137.7°`** | Deep knee tuck during Passing/Recovery clears the ground & creates unmistakable running silhouette |
| **Arm Swing (Hand Z Span)** | `0.082 m` (compact sprint guard) | `0.681 m` (full pendulum) | Candidate A uses natural pendulum; B uses compact/pumping sprint; C uses exaggerated silhouette arc |

---

## 3. Procedural & Rigging Principles Synthesized
1. **Veloren Non-Sinusoidal Shaping & Phase Architecture**:
   - Replace pure `sin(t)` with shaped waves (e.g., `sin(t) / sqrt(a + b * sin^2(t))` or asymmetric Hermite splines) so extremities accelerate briskly through `Passing` and linger/snap cleanly at `Push-off` and `Contact`.
   - Vertical bounce runs at **2× stride frequency** (two dips and two flight peaks per L+R cycle).
   - **Head counter-rotation**: Apply negative pitch (`-0.5×` to `-0.8×` of Spine+Pelvis lean) and counter-yaw on `Head` so the oversized 3-head-tall head remains stable and forward-looking.
   - **Elliptical Hand/Foot Arcs**: Hands trace an oval in YZ (forward/back + vertical lift on forward swing) rather than a stiff 1D hinge.
2. **Animation Mentor 5-Stage Pipeline**:
   - **Blocking** (`Contact`, `Down`, `Passing/Recovery`, `Push-off`, `Flight` for L & R) → **Visual Inspection of Key Poses** → **Mirroring** → **Breakdown** (pelvis/spine/head cascade delay, foot-toe roll) → **Splining** → **Polish** (silhouette & timing snaps).
3. **Foot-Locking & Speed Consistency (Holden / Kovar / UE5)**:
   - Never sacrifice knee cushion, push-off extension, or natural lean just to push foot slip to `0.000 vox`.
   - Avoid knee popping by keeping stance knee slightly flexed at Contact/Mid-stance (`5°–20°`) and smoothly transitioning into Push-off.
   - Validate world-motion coherence across **0.8×, 1.0× (recommended), 1.2×**, and a **common comparison speed**, matching UE5's ±15–20% Pose Warping sweet spot.
