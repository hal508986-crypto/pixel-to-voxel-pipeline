// R13 採否判断用: 同じ破片(Compound Box)を Jolt Physics と 自前ソルバ(destructible_phys.h) で落下させ、1ステップ時間・安定性・休止を比較する。
// 任意ビルド（Jolt は MIT。ビルド手順は docs/research/r13-destructible-microvoxel/IMPLEMENTATION_LOG.md の「Jolt ビルド手順」）。
// 使い方: jolt_bench.exe <vgrid> <hitFrac fz> [threads]
#include <Jolt/Jolt.h>
#include <Jolt/RegisterTypes.h>
#include <Jolt/Core/Factory.h>
#include <Jolt/Core/TempAllocator.h>
#include <Jolt/Core/JobSystemThreadPool.h>
#include <Jolt/Physics/PhysicsSettings.h>
#include <Jolt/Physics/PhysicsSystem.h>
#include <Jolt/Physics/Collision/Shape/BoxShape.h>
#include <Jolt/Physics/Collision/Shape/StaticCompoundShape.h>
#include <Jolt/Physics/Body/BodyCreationSettings.h>

#include <chrono>
#include <cstdio>
#include <thread>

#include "../src/destructible_phys.h"

JPH_SUPPRESS_WARNINGS
using namespace JPH;
using namespace JPH::literals;

namespace Layers { static constexpr ObjectLayer NON_MOVING = 0, MOVING = 1, NUM_LAYERS = 2; }
namespace BPL { static constexpr BroadPhaseLayer NON_MOVING(0), MOVING(1); static constexpr uint NUM_LAYERS(2); }
class OLPF : public ObjectLayerPairFilter { public: bool ShouldCollide(ObjectLayer a, ObjectLayer b) const override { return a == Layers::MOVING || b == Layers::MOVING; } };
class BPLI : public BroadPhaseLayerInterface { public: uint GetNumBroadPhaseLayers() const override { return BPL::NUM_LAYERS; }
    BroadPhaseLayer GetBroadPhaseLayer(ObjectLayer l) const override { return l == Layers::NON_MOVING ? BPL::NON_MOVING : BPL::MOVING; }
#if defined(JPH_EXTERNAL_PROFILE) || defined(JPH_PROFILE_ENABLED)
    const char* GetBroadPhaseLayerName(BroadPhaseLayer) const override { return "x"; }
#endif
};
class OBPLF : public ObjectVsBroadPhaseLayerFilter { public: bool ShouldCollide(ObjectLayer a, BroadPhaseLayer b) const override { return a == Layers::MOVING || b == BPL::MOVING; } };

static double Pct(std::vector<double>& v, double p) { std::sort(v.begin(), v.end()); return v[std::min(v.size() - 1, size_t(p * v.size()))]; }

int main(int argc, char** argv) {
    if (argc < 3) return 2;
    int threads = argc >= 4 ? std::atoi(argv[3]) : 0;
    std::vector<uint8_t> blob; r13::Vgrid g; std::string err;
    if (!r13::ReadFile(argv[1], blob) || !r13::ParseVgrid(blob, g, err)) { std::printf("vgrid load failed\n"); return 1; }
    r13::Volume vol; vol.Init(g);
    // 大崩落: 水平全断 → 上部全体が分離
    double fz = std::atof(argv[2]);
    const r13::Record& rec = vol.Step(r13::BoxEvent(g.sx / 2.0, g.sy / 2.0, fz * (g.sz - 1), g.sx, g.sy, 1.0, 100000));
    r13::FragmentSet fs = r13::BuildFragments(vol, rec.detached, rec.detachedPayload, 24);
    size_t boxes = 0; for (auto& b : fs.bodies) boxes += b.boxes.size();
    std::printf("fragments: %zu bodies, %zu boxes total (avg %.1f/body), particles %zu\n", fs.bodies.size(), boxes, double(boxes) / std::max<size_t>(1, fs.bodies.size()), fs.particleIdx.size());

    // ---- 自前ソルバ
    r13::PhysWorld w; w.vol = &vol; w.wm.Set(g.sx, g.sy, 24.0f, 0.0f); w.tileVox = 24;
    for (size_t i = 0; i < fs.bodies.size(); ++i) w.bodies.push_back(w.MakeBody(fs.bodies[i], int(i)));
    std::vector<double> own;
    int steps = 120 * 6;
    for (int i = 0; i < steps; ++i) { auto t0 = std::chrono::high_resolution_clock::now(); w.Step(1.0 / 120); own.push_back(std::chrono::duration<double, std::milli>(std::chrono::high_resolution_clock::now() - t0).count()); }
    double ownMax = 0; for (double v : own) ownMax = std::max(ownMax, v);
    std::printf("OWN   : p50=%.3f p95=%.3f max=%.3f ms/step, active at end %d/%zu\n", Pct(own, 0.5), Pct(own, 0.95), ownMax, w.Active(), w.bodies.size());

    // ---- Jolt
    RegisterDefaultAllocator(); Factory::sInstance = new Factory(); RegisterTypes();
    TempAllocatorImpl temp(32 * 1024 * 1024);
    JobSystemThreadPool jobs(cMaxPhysicsJobs, cMaxPhysicsBarriers, threads);
    BPLI bpli; OBPLF obplf; OLPF olpf;
    PhysicsSystem ps; ps.Init(8192, 0, 8192, 8192, bpli, obplf, olpf);
    ps.SetGravity(Vec3(0, -9.81f, 0));
    BodyInterface& bi = ps.GetBodyInterface();
    bi.CreateAndAddBody(BodyCreationSettings(new BoxShape(Vec3(50, 1, 50)), RVec3(0, -1, 0), Quat::sIdentity(), EMotionType::Static, Layers::NON_MOVING), EActivation::DontActivate);
    r13::PhysWorld conv; conv.wm.Set(g.sx, g.sy, 24.0f, 0.0f);
    std::vector<BodyID> ids;
    for (const auto& b : fs.bodies) {
        StaticCompoundShapeSettings cs;
        const double vs = 1.0 / 24.0;
        for (const auto& bx : b.boxes) {
            // voxel 添字 [lo,hi] 両端含む → 境界 [lo, hi+1] → COM基準ローカル(world軸: x→X, z→Y, y→-Z)
            double c[3] = {(bx.lo[0] + bx.hi[0] + 1) * 0.5 - (b.com[0] + 0.5), (bx.lo[1] + bx.hi[1] + 1) * 0.5 - (b.com[1] + 0.5), (bx.lo[2] + bx.hi[2] + 1) * 0.5 - (b.com[2] + 0.5)};
            double h[3] = {(bx.hi[0] - bx.lo[0] + 1) * 0.5 * vs, (bx.hi[1] - bx.lo[1] + 1) * 0.5 * vs, (bx.hi[2] - bx.lo[2] + 1) * 0.5 * vs};
            cs.AddShape(Vec3(float(c[0] * vs), float(c[2] * vs), float(-c[1] * vs)), Quat::sIdentity(), new BoxShape(Vec3(float(h[0]), float(h[2]), float(h[1])), 0.0f));
        }
        ShapeRefC shape = cs.Create().Get();
        r13::V3 com = conv.BoundaryToWorld(b.com[0] + 0.5, b.com[1] + 0.5, b.com[2] + 0.5);
        BodyCreationSettings bcs(shape, RVec3(float(com.x), float(com.y), float(com.z)), Quat::sIdentity(), EMotionType::Dynamic, Layers::MOVING);
        bcs.mOverrideMassProperties = EOverrideMassProperties::MassAndInertiaProvided; bcs.mMassPropertiesOverride.mMass = float(b.massKg);
        { // 計算済みの慣性(voxel軸)を world 軸へ: I_w = P I P^T, world = P*vox (x→X, y→-Z, z→Y)
            const double P[3][3] = {{1, 0, 0}, {0, 0, 1}, {0, -1, 0}};
            Mat44 I = Mat44::sIdentity();
            for (int r = 0; r < 3; ++r) for (int c = 0; c < 3; ++c) { double sum = 0; for (int k = 0; k < 3; ++k) for (int l = 0; l < 3; ++l) sum += P[r][k] * b.inertia[k][l] * P[c][l]; I(r, c) = float(sum); }
            bcs.mMassPropertiesOverride.mInertia = I; }
        ids.push_back(bi.CreateAndAddBody(bcs, EActivation::Activate));
    }
    ps.OptimizeBroadPhase();
    std::vector<double> jolt; int activeEnd = 0; bool finite = true;
    for (int i = 0; i < steps; ++i) { auto t0 = std::chrono::high_resolution_clock::now(); ps.Update(1.0f / 120.0f, 1, &temp, &jobs); jolt.push_back(std::chrono::duration<double, std::milli>(std::chrono::high_resolution_clock::now() - t0).count()); }
    for (auto id : ids) { activeEnd += bi.IsActive(id); RVec3 p = bi.GetCenterOfMassPosition(id); if (!std::isfinite(p.GetY()) || p.GetY() < -1.0f) finite = false; }
    double joltMax = 0; for (double v : jolt) joltMax = std::max(joltMax, v);
    std::printf("JOLT  : p50=%.3f p95=%.3f max=%.3f ms/step (worker threads=%d), active at end %d/%zu, stable=%s\n", Pct(jolt, 0.5), Pct(jolt, 0.95), joltMax, threads, activeEnd, ids.size(), finite ? "yes" : "NO");
    UnregisterTypes(); delete Factory::sInstance; Factory::sInstance = nullptr;
    return 0;
}
