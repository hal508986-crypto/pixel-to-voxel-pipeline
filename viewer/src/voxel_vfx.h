#pragma once

#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"
#include "voxel_instancing.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

struct VfxPresetColors
{
    const char* name;
    Color fire[5];
    Color smoke[3];
    Vector3 mouthLight;
    Vector3 groundLight;
    Color coreGlow;
    Color groundGlow;
};

static inline const VfxPresetColors& GetVfxPreset(int idx)
{
    static const VfxPresetColors kPresets[4] = {
        {
            "fire_breath",
            { { 255, 247, 194, 255 }, { 255, 212, 59, 255 }, { 255, 140, 26, 255 }, { 232, 69, 30, 255 }, { 166, 31, 31, 255 } },
            { { 99, 85, 107, 255 }, { 75, 64, 84, 255 }, { 54, 46, 61, 255 } },
            { 1.0f, 0.56f, 0.17f },
            { 1.0f, 0.34f, 0.11f },
            { 255, 232, 165, 255 },
            { 255, 108, 36, 255 }
        },
        {
            "ice_breath",
            { { 242, 255, 255, 255 }, { 168, 240, 255, 255 }, { 79, 210, 255, 255 }, { 38, 136, 235, 255 }, { 26, 72, 158, 255 } },
            { { 185, 215, 234, 255 }, { 137, 174, 201, 255 }, { 92, 124, 153, 255 } },
            { 0.44f, 0.89f, 1.0f },
            { 0.22f, 0.61f, 1.0f },
            { 216, 251, 255, 255 },
            { 79, 200, 255, 255 }
        },
        {
            "poison_breath",
            { { 234, 255, 176, 255 }, { 166, 242, 73, 255 }, { 82, 204, 61, 255 }, { 42, 143, 58, 255 }, { 75, 36, 107, 255 } },
            { { 76, 45, 94, 255 }, { 54, 34, 69, 255 }, { 36, 23, 46, 255 } },
            { 0.54f, 1.0f, 0.28f },
            { 0.32f, 0.78f, 0.22f },
            { 212, 255, 133, 255 },
            { 98, 217, 59, 255 }
        },
        {
            "dark_breath",
            { { 245, 214, 255, 255 }, { 209, 117, 255, 255 }, { 153, 56, 230, 255 }, { 93, 28, 166, 255 }, { 42, 15, 77, 255 } },
            { { 47, 33, 59, 255 }, { 30, 22, 41, 255 }, { 18, 13, 26, 255 } },
            { 0.76f, 0.38f, 1.0f },
            { 0.54f, 0.17f, 0.89f },
            { 235, 189, 255, 255 },
            { 164, 69, 245, 255 }
        }
    };
    return kPresets[((idx % 4) + 4) % 4];
}

static inline int ParseVfxPresetIndex(const std::string& arg)
{
    if (arg == "fire" || arg == "fire_breath") return 0;
    if (arg == "ice" || arg == "ice_breath") return 1;
    if (arg == "poison" || arg == "poison_breath") return 2;
    if (arg == "dark" || arg == "dark_breath") return 3;
    return -1;
}

class BreathVfxSystem
{
public:
    struct FireParticle
    {
        bool alive = false;
        int kind = 0; // 0=stream, 1=charge, 2=ember, 3=ground-linger
        Vector3 pos{};
        Vector3 vel{};
        Vector3 rot{};
        Vector3 avel{};
        float age = 0.0f;
        float life = 1.0f;
        float baseSize = 0.08f;
        bool groundHit = false;
    };

    struct SmokeParticle
    {
        bool alive = false;
        Vector3 pos{};
        Vector3 vel{};
        Vector3 rot{};
        Vector3 avel{};
        float age = 0.0f;
        float life = 1.0f;
        float baseSize = 0.10f;
        int colorIdx = 0;
    };

    struct HaloItem
    {
        Vector3 pos{};
        float size = 0.2f;
        Color tint{};
    };

    int presetIdx = 0;
    float chargeEnd = 0.85f;
    float sprayEnd = 2.75f;
    float floorY = 0.0f;

    Vector3 mouthLightPos{};
    Vector3 mouthLightColor{};
    float mouthLightPower = 0.0f;

    Vector3 groundLightPos{};
    Vector3 groundLightColor{};
    float groundLightPower = 0.0f;

    void Init()
    {
        if (initialized_) return;
        cubeMesh_ = GenMeshCube(1.0f, 1.0f, 1.0f);
        cubeMat_ = LoadMaterialDefault();
        glowTex_ = MakeRadialGlowTexture(64);
        fires_.resize(640);
        smokes_.resize(240);
        for (int i = 0; i < 5; ++i)
        {
            fireBuckets_[i].reserve(256);
            fireBufs_[i].Reserve(256);
        }
        for (int i = 0; i < 3; ++i)
        {
            smokeBuckets_[i].reserve(128);
            smokeBufs_[i].Reserve(128);
        }
        initialized_ = true;
    }

    void Unload()
    {
        if (!initialized_) return;
        for (int i = 0; i < 5; ++i) fireBufs_[i].Unload();
        for (int i = 0; i < 3; ++i) smokeBufs_[i].Unload();
        UnloadMesh(cubeMesh_);
        cubeMat_.shader.id = rlGetShaderIdDefault();
        UnloadMaterial(cubeMat_);
        if (glowTex_.id > 0) UnloadTexture(glowTex_);
        initialized_ = false;
    }

    void Reset(uint32_t seed = 202604u)
    {
        rngState_ = seed;
        for (auto& p : fires_) p.alive = false;
        for (auto& s : smokes_) s.alive = false;
        fireCursor_ = 0;
        smokeCursor_ = 0;
        accCharge_ = accSpray_ = accEmber_ = accSmoke_ = 0.0f;
        mouthLightPower = 0.0f;
        groundLightPower = 0.0f;
        coreOp_ = 0.0f;
        groundGlowOp_ = 0.0f;
        halos_.clear();
    }

    static bool GetMuzzleFromBone(
        const Model& model,
        const ModelAnimation* anim,
        int frame,
        const Matrix& fullWorld,
        Vector3& outOrigin,
        Vector3& outDir)
    {
        int headIdx = -1;
        for (int i = 0; i < model.boneCount; ++i)
        {
            if (std::strcmp(model.bones[i].name, "Head") == 0)
            {
                headIdx = i;
                break;
            }
        }
        Matrix boneMat = MatrixIdentity();
        if (headIdx >= 0)
        {
            Transform tr = (anim != nullptr && anim->framePoses != nullptr && anim->frameCount > 0)
                ? anim->framePoses[std::clamp(frame, 0, anim->frameCount - 1)][headIdx]
                : model.bindPose[headIdx];
            Matrix ms = MatrixScale(tr.scale.x, tr.scale.y, tr.scale.z);
            Matrix mr = QuaternionToMatrix(tr.rotation);
            Matrix mt = MatrixTranslate(tr.translation.x, tr.translation.y, tr.translation.z);
            boneMat = MatrixMultiply(MatrixMultiply(ms, mr), mt);
        }
        Matrix toWorld = MatrixMultiply(boneMat, fullWorld);
        Vector3 localOrigin = (headIdx >= 0) ? Vector3{ -0.01f, -0.22f, 0.28f } : Vector3{ 0.0f, 0.95f, 0.55f };
        Vector3 localAim    = (headIdx >= 0) ? Vector3{ -0.01f, -0.44f, 1.06f } : Vector3{ 0.0f, 0.65f, 1.55f };
        outOrigin = Vector3Transform(localOrigin, toWorld);
        Vector3 aimW = Vector3Transform(localAim, toWorld);
        outDir = Vector3Normalize(Vector3Subtract(aimW, outOrigin));
        return headIdx >= 0;
    }

    void SimulateToFraction(
        const Model& model,
        const ModelAnimation* anim,
        float frac,
        const Matrix& fullWorld,
        float durationSec = 3.75f,
        uint32_t seed = 202604u)
    {
        Reset(seed);
        float targetT = std::clamp(frac, 0.0f, 1.0f) * durationSec;
        const float dt = 0.025f;
        int steps = std::max(1, static_cast<int>(std::ceil(targetT / dt)));
        float stepDt = (targetT > 0.001f) ? (targetT / steps) : dt;
        int fc = (anim != nullptr) ? std::max(1, anim->frameCount) : 1;
        for (int i = 0; i < steps; ++i)
        {
            float t = (i + 1) * stepDt;
            int fr = std::clamp(static_cast<int>(std::round((t / durationSec) * (fc - 1))), 0, fc - 1);
            Vector3 origin{}, dir{};
            GetMuzzleFromBone(model, anim, fr, fullWorld, origin, dir);
            Step(stepDt, origin, dir, t, durationSec, true);
        }
    }

    void Step(float dt, Vector3 origin, Vector3 dir, float clipTime, float clipDur, bool emitting)
    {
        const auto& preset = GetVfxPreset(presetIdx);
        dir = Vector3Normalize(dir);
        Vector3 worldUp{ 0.0f, 1.0f, 0.0f };
        Vector3 right = Vector3Normalize(Vector3CrossProduct(worldUp, dir));
        if (Vector3LengthSqr(right) < 1e-5f) right = { 1.0f, 0.0f, 0.0f };
        Vector3 up = Vector3CrossProduct(dir, right);

        bool inCharge = emitting && (clipTime < chargeEnd);
        bool inSpray = emitting && (clipTime >= chargeEnd && clipTime < sprayEnd);

        if (inCharge)
        {
            float f = clipTime / std::max(0.01f, chargeEnd);
            accCharge_ += dt * (32.0f + 78.0f * f);
            while (accCharge_ >= 1.0f) { accCharge_ -= 1.0f; SpawnCharge(origin); }
        }
        else if (inSpray)
        {
            accSpray_ += dt * 310.0f;
            while (accSpray_ >= 1.0f) { accSpray_ -= 1.0f; SpawnStream(origin, dir, right, up); }
            accEmber_ += dt * 58.0f;
            while (accEmber_ >= 1.0f) { accEmber_ -= 1.0f; SpawnEmber(origin, dir, right, up); }
        }
        else if (emitting)
        {
            float cool = (clipTime - sprayEnd) / std::max(0.01f, clipDur - sprayEnd);
            accSmoke_ += dt * std::max(0.0f, 15.0f * (1.0f - cool));
            while (accSmoke_ >= 1.0f)
            {
                accSmoke_ -= 1.0f;
                SpawnSmoke({ origin.x, origin.y + 0.04f, origin.z }, { dir.x * 0.25f, 0.28f, dir.z * 0.25f }, 0.075f);
            }
            accEmber_ += dt * std::max(0.0f, 10.0f * (1.0f - cool));
            while (accEmber_ >= 1.0f) { accEmber_ -= 1.0f; SpawnEmber(origin, dir, right, up); }
        }

        int impactCount = 0;
        Vector3 impSum{ 0.0f, 0.0f, 0.0f };
        halos_.clear();
        halos_.reserve(96);

        for (size_t i = 0; i < fires_.size(); ++i)
        {
            auto& p = fires_[i];
            if (!p.alive) continue;
            p.age += dt;
            if (p.age >= p.life) { p.alive = false; continue; }
            float t = p.age / p.life;

            if (p.kind == 1)
            {
                p.pos = Vector3Add(p.pos, Vector3Scale(p.vel, dt));
            }
            else if (p.kind == 0)
            {
                float drag = std::exp(-1.55f * dt);
                p.vel.x *= drag;
                p.vel.z *= drag;
                p.vel.y = p.vel.y * drag + 0.95f * dt;
                p.pos = Vector3Add(p.pos, Vector3Scale(p.vel, dt));
                float fy = floorY + p.baseSize * 0.5f;
                if (p.pos.y < fy)
                {
                    p.pos.y = fy;
                    if (!p.groundHit)
                    {
                        p.groundHit = true;
                        p.vel.y = 0.25f + Rand01() * 0.65f;
                        p.vel.x += (Rand01() - 0.5f) * 2.3f;
                        p.vel.z += (Rand01() - 0.2f) * 1.4f;
                        if (Rand01() < 0.16f) SpawnSmoke({ p.pos.x, fy + 0.06f, p.pos.z }, { p.vel.x * 0.22f, 0.35f, p.vel.z * 0.22f }, 0.11f);
                        if (Rand01() < 0.20f) SpawnLinger(p.pos.x, p.pos.z);
                    }
                    else
                    {
                        p.vel.y = std::fabs(p.vel.y) * 0.2f;
                        p.vel.x *= 0.88f;
                        p.vel.z *= 0.88f;
                    }
                }
                if (p.groundHit) { impSum = Vector3Add(impSum, p.pos); ++impactCount; }
                if (t > 0.66f && (t - dt / p.life) <= 0.66f && Rand01() < 0.14f)
                {
                    SpawnSmoke({ p.pos.x, p.pos.y + 0.06f, p.pos.z }, { p.vel.x * 0.2f, 0.45f, p.vel.z * 0.2f }, 0.095f);
                }
            }
            else if (p.kind == 2)
            {
                p.vel.y -= 4.2f * dt;
                p.pos = Vector3Add(p.pos, Vector3Scale(p.vel, dt));
                if (p.pos.y < floorY + 0.02f)
                {
                    p.pos.y = floorY + 0.02f;
                    p.vel.y = std::fabs(p.vel.y) * 0.42f;
                    p.vel.x *= 0.72f;
                    p.vel.z *= 0.72f;
                }
            }
            else
            {
                p.pos = Vector3Add(p.pos, Vector3Scale(p.vel, dt));
                p.vel.x *= 0.94f;
                p.vel.z *= 0.94f;
                if (t > 0.5f && (t - dt / p.life) <= 0.5f && Rand01() < 0.35f)
                {
                    SpawnSmoke({ p.pos.x, p.pos.y + 0.04f, p.pos.z }, { 0.0f, 0.35f, 0.0f }, 0.08f);
                }
                impSum = Vector3Add(impSum, p.pos);
                ++impactCount;
            }

            p.rot = Vector3Add(p.rot, Vector3Scale(p.avel, dt));

            if ((p.kind == 0 && t < 0.78f && (i % 3 == 0)) || (p.kind == 3 && t < 0.65f && (i % 4 == 0)))
            {
                if (halos_.size() < 96)
                {
                    float sz = FireSize(p, t);
                    Color col = FireColor(preset, p, t);
                    float alpha = std::clamp(0.42f * (1.0f - std::min(1.0f, t) * 0.75f), 0.0f, 1.0f);
                    col.a = static_cast<unsigned char>(alpha * 255.0f);
                    halos_.push_back({ p.pos, sz * 4.8f, col });
                }
            }
        }

        for (auto& s : smokes_)
        {
            if (!s.alive) continue;
            s.age += dt;
            if (s.age >= s.life) { s.alive = false; continue; }
            float drag = std::exp(-1.8f * dt);
            s.vel.x *= drag;
            s.vel.z *= drag;
            s.pos = Vector3Add(s.pos, Vector3Scale(s.vel, dt));
            s.rot = Vector3Add(s.rot, Vector3Scale(s.avel, dt));
        }

        float flicker = 0.88f + 0.24f * std::sin(clipTime * 37.0f);
        mouthLightPos = Vector3Add(origin, Vector3Scale(dir, 0.14f));
        mouthLightColor = preset.mouthLight;
        if (inCharge)
        {
            float cf = clipTime / std::max(0.01f, chargeEnd);
            mouthLightPower = 1.15f * std::pow(cf, 1.3f) * flicker;
            coreScale_ = 0.48f + 0.78f * cf;
            coreOp_ = 0.48f + 0.52f * cf;
        }
        else if (inSpray)
        {
            mouthLightPower = 1.95f * flicker;
            coreScale_ = 1.38f * flicker;
            coreOp_ = 0.96f;
        }
        else if (emitting)
        {
            float fade = std::max(0.0f, 1.0f - (clipTime - sprayEnd) / 0.45f);
            mouthLightPower = 0.55f * fade;
            coreScale_ = 0.4f;
            coreOp_ = 0.0f;
        }
        else
        {
            mouthLightPower = 0.0f;
            coreOp_ = 0.0f;
        }
        corePos_ = Vector3Add(origin, Vector3Scale(dir, 0.12f));

        groundLightColor = preset.groundLight;
        if (impactCount > 0)
        {
            Vector3 avg = Vector3Scale(impSum, 1.0f / static_cast<float>(impactCount));
            groundLightPos = { avg.x, floorY + 0.42f, avg.z };
            groundLightPower = std::min(2.15f, impactCount * 0.028f) * flicker;
            groundGlowPos_ = { avg.x, floorY + 0.26f, avg.z };
            groundGlowScale_ = std::min(3.1f, 1.35f + impactCount * 0.022f) * flicker;
            groundGlowOp_ = std::min(0.84f, 0.22f + impactCount * 0.012f);
        }
        else
        {
            groundLightPower = 0.0f;
            groundGlowOp_ = 0.0f;
        }
    }

    void DrawVoxels(Shader& litShader, int useSkinLoc, int enableLitLoc, bool restoreLit)
    {
        if (!initialized_) return;
        const auto& preset = GetVfxPreset(presetIdx);
        cubeMat_.shader = litShader;
        int off = 0, on = 1;
        SetShaderValue(litShader, useSkinLoc, &off, SHADER_UNIFORM_INT);

        // 1) Fire / charge / ember / linger (Unlit free-rotating voxels)
        SetShaderValue(litShader, enableLitLoc, &off, SHADER_UNIFORM_INT);
        for (const auto& p : fires_)
        {
            if (!p.alive) continue;
            float t = p.age / p.life;
            float sz = FireSize(p, t);
            if (sz < 0.002f) continue;
            cubeMat_.maps[MATERIAL_MAP_DIFFUSE].color = FireColor(preset, p, t);
            Matrix m = MatrixMultiply(MatrixMultiply(MatrixScale(sz, sz, sz), MatrixRotateXYZ(p.rot)), MatrixTranslate(p.pos.x, p.pos.y, p.pos.z));
            DrawMesh(cubeMesh_, cubeMat_, m);
        }

        // 2) Smoke (Lit free-rotating voxels with directional shading)
        SetShaderValue(litShader, enableLitLoc, &on, SHADER_UNIFORM_INT);
        for (const auto& s : smokes_)
        {
            if (!s.alive) continue;
            float t = s.age / s.life;
            float sz = s.baseSize * (t < 0.3f ? (0.5f + (t / 0.3f) * 0.7f) : (1.2f * (1.0f - (t - 0.3f) / 0.7f)));
            if (sz < 0.002f) continue;
            cubeMat_.maps[MATERIAL_MAP_DIFFUSE].color = preset.smoke[std::clamp(s.colorIdx, 0, 2)];
            Matrix m = MatrixMultiply(MatrixMultiply(MatrixScale(sz, sz, sz), MatrixRotateXYZ(s.rot)), MatrixTranslate(s.pos.x, s.pos.y, s.pos.z));
            DrawMesh(cubeMesh_, cubeMat_, m);
        }

        int litRestore = restoreLit ? 1 : 0;
        SetShaderValue(litShader, enableLitLoc, &litRestore, SHADER_UNIFORM_INT);
    }

    // Batched persistent GPU-instanced voxel VFX draw (up to 880 particles -> at most 8 draw calls, 100% identical visuals).
    void DrawVoxelsInstanced(Shader& instShader, int instUseSkinLoc, int instEnableLitLoc, bool restoreLit)
    {
        if (!initialized_) return;
        const auto& preset = GetVfxPreset(presetIdx);

        for (int i = 0; i < 5; ++i) fireBuckets_[i].clear();
        for (int i = 0; i < 3; ++i) smokeBuckets_[i].clear();

        for (const auto& p : fires_)
        {
            if (!p.alive) continue;
            float t = p.age / p.life;
            float sz = FireSize(p, t);
            if (sz < 0.002f) continue;
            int idx = FireColorIndex(p, t);
            Matrix m = MatrixMultiply(MatrixMultiply(MatrixScale(sz, sz, sz), MatrixRotateXYZ(p.rot)), MatrixTranslate(p.pos.x, p.pos.y, p.pos.z));
            fireBuckets_[idx].push_back(MatrixToFloatV(m));
        }

        for (const auto& s : smokes_)
        {
            if (!s.alive) continue;
            float t = s.age / s.life;
            float sz = s.baseSize * (t < 0.3f ? (0.5f + (t / 0.3f) * 0.7f) : (1.2f * (1.0f - (t - 0.3f) / 0.7f)));
            if (sz < 0.002f) continue;
            int idx = std::clamp(s.colorIdx, 0, 2);
            Matrix m = MatrixMultiply(MatrixMultiply(MatrixScale(sz, sz, sz), MatrixRotateXYZ(s.rot)), MatrixTranslate(s.pos.x, s.pos.y, s.pos.z));
            smokeBuckets_[idx].push_back(MatrixToFloatV(m));
        }

        int off = 0, on = 1;
        if (instUseSkinLoc >= 0) SetShaderValue(instShader, instUseSkinLoc, &off, SHADER_UNIFORM_INT);

        bool anyFire = false;
        for (int i = 0; i < 5; ++i) if (!fireBuckets_[i].empty()) { anyFire = true; break; }
        bool anySmoke = false;
        for (int i = 0; i < 3; ++i) if (!smokeBuckets_[i].empty()) { anySmoke = true; break; }

        if (anyFire)
        {
            if (instEnableLitLoc >= 0) SetShaderValue(instShader, instEnableLitLoc, &off, SHADER_UNIFORM_INT);
            InstancedDrawPass pass;
            pass.Begin(instShader);
            for (int i = 0; i < 5; ++i)
            {
                if (fireBuckets_[i].empty()) continue;
                fireBufs_[i].UploadFloat16(fireBuckets_[i], true);
                cubeMat_.maps[MATERIAL_MAP_DIFFUSE].color = preset.fire[i];
                pass.DrawMeshPersistent(cubeMesh_, cubeMat_, fireBufs_[i]);
            }
            pass.End();
        }

        if (anySmoke)
        {
            if (instEnableLitLoc >= 0) SetShaderValue(instShader, instEnableLitLoc, &on, SHADER_UNIFORM_INT);
            InstancedDrawPass pass;
            pass.Begin(instShader);
            for (int i = 0; i < 3; ++i)
            {
                if (smokeBuckets_[i].empty()) continue;
                smokeBufs_[i].UploadFloat16(smokeBuckets_[i], true);
                cubeMat_.maps[MATERIAL_MAP_DIFFUSE].color = preset.smoke[i];
                pass.DrawMeshPersistent(cubeMesh_, cubeMat_, smokeBufs_[i]);
            }
            pass.End();
        }

        int litRestore = restoreLit ? 1 : 0;
        if (instEnableLitLoc >= 0) SetShaderValue(instShader, instEnableLitLoc, &litRestore, SHADER_UNIFORM_INT);
    }

    void DrawAdditiveGlows(const Camera3D& cam)
    {
        if (!initialized_ || glowTex_.id == 0) return;
        const auto& preset = GetVfxPreset(presetIdx);
        rlDrawRenderBatchActive();
        rlDisableDepthMask();
        BeginBlendMode(BLEND_ADDITIVE);

        if (groundGlowOp_ > 0.02f)
        {
            Color c = preset.groundGlow;
            c.a = static_cast<unsigned char>(std::clamp(groundGlowOp_, 0.0f, 1.0f) * 255.0f);
            DrawBillboard(cam, glowTex_, groundGlowPos_, groundGlowScale_, c);
        }
        for (const auto& h : halos_)
        {
            DrawBillboard(cam, glowTex_, h.pos, h.size, h.tint);
        }
        if (coreOp_ > 0.02f)
        {
            Color c = preset.coreGlow;
            c.a = static_cast<unsigned char>(std::clamp(coreOp_, 0.0f, 1.0f) * 255.0f);
            DrawBillboard(cam, glowTex_, corePos_, coreScale_, c);
        }

        rlDrawRenderBatchActive();
        EndBlendMode();
        rlEnableDepthMask();
    }

private:
    bool initialized_ = false;
    Mesh cubeMesh_{};
    Material cubeMat_{};
    Texture2D glowTex_{};
    std::vector<FireParticle> fires_;
    std::vector<SmokeParticle> smokes_;
    std::vector<HaloItem> halos_;
    std::vector<float16> fireBuckets_[5];
    std::vector<float16> smokeBuckets_[3];
    PersistentInstanceBuffer fireBufs_[5];
    PersistentInstanceBuffer smokeBufs_[3];
    size_t fireCursor_ = 0;
    size_t smokeCursor_ = 0;
    float accCharge_ = 0.0f, accSpray_ = 0.0f, accEmber_ = 0.0f, accSmoke_ = 0.0f;
    uint32_t rngState_ = 202604u;

    Vector3 corePos_{};
    float coreScale_ = 0.5f, coreOp_ = 0.0f;
    Vector3 groundGlowPos_{};
    float groundGlowScale_ = 1.0f, groundGlowOp_ = 0.0f;

    float Rand01()
    {
        rngState_ += 0x6D2B79F5u;
        uint32_t t = rngState_;
        t = (t ^ (t >> 15)) * (t | 1u);
        t ^= t + (t ^ (t >> 7)) * (t | 61u);
        return static_cast<float>((t ^ (t >> 14))) / 4294967296.0f;
    }

    static Texture2D MakeRadialGlowTexture(int size)
    {
        Image img = GenImageColor(size, size, BLANK);
        float half = (size - 1) * 0.5f;
        for (int y = 0; y < size; ++y)
        {
            for (int x = 0; x < size; ++x)
            {
                float dx = (x - half) / half;
                float dy = (y - half) / half;
                float r = std::sqrt(dx * dx + dy * dy);
                float a = 0.0f;
                if (r < 1.0f)
                {
                    float u = 1.0f - r;
                    a = u * u * (0.45f + 0.55f * u);
                }
                Color c{ 255, 255, 255, static_cast<unsigned char>(std::clamp(a, 0.0f, 1.0f) * 255.0f) };
                ImageDrawPixel(&img, x, y, c);
            }
        }
        Texture2D tex = LoadTextureFromImage(img);
        SetTextureFilter(tex, TEXTURE_FILTER_BILINEAR);
        UnloadImage(img);
        return tex;
    }

    static float FireSize(const FireParticle& p, float t)
    {
        if (p.kind == 1) return p.baseSize * (1.0f - t * 0.62f);
        if (p.kind == 2) return p.baseSize * (1.0f - t * 0.70f);
        if (p.kind == 3) return p.baseSize * (1.0f - t * 0.85f) * (0.85f + 0.25f * std::sin(p.age * 28.0f));
        float grow = (t < 0.22f) ? (0.55f + (t / 0.22f) * 0.65f) : (1.20f * (1.0f - (t - 0.22f) / 0.78f));
        return std::max(0.001f, p.baseSize * grow);
    }

    static int FireColorIndex(const FireParticle& p, float t)
    {
        if (p.kind == 1) return (t < 0.45f) ? 1 : 0;
        if (p.kind == 2) return (t < 0.40f) ? 0 : ((t < 0.75f) ? 2 : 3);
        if (p.kind == 3) return (t < 0.35f) ? 2 : ((t < 0.70f) ? 3 : 4);
        if (t < 0.14f) return 0;
        if (t < 0.30f) return 1;
        if (t < 0.52f) return 2;
        if (t < 0.74f) return 3;
        return 4;
    }

    static Color FireColor(const VfxPresetColors& preset, const FireParticle& p, float t)
    {
        return preset.fire[FireColorIndex(p, t)];
    }

    FireParticle& AllocFire()
    {
        FireParticle& p = fires_[fireCursor_];
        fireCursor_ = (fireCursor_ + 1) % fires_.size();
        return p;
    }

    SmokeParticle& AllocSmoke()
    {
        SmokeParticle& s = smokes_[smokeCursor_];
        smokeCursor_ = (smokeCursor_ + 1) % smokes_.size();
        return s;
    }

    void SpawnCharge(Vector3 o)
    {
        auto& p = AllocFire();
        float th = Rand01() * 2.0f * PI;
        float ph = (Rand01() - 0.5f) * PI * 0.85f;
        float dist = 0.28f + Rand01() * 0.48f;
        p.alive = true; p.kind = 1; p.groundHit = false;
        p.pos = { o.x + std::cos(th) * std::cos(ph) * dist, o.y + std::sin(ph) * dist, o.z + std::sin(th) * std::cos(ph) * dist };
        p.life = 0.24f + Rand01() * 0.16f; p.age = 0.0f;
        p.vel = Vector3Scale(Vector3Subtract(o, p.pos), 1.0f / p.life);
        p.baseSize = 0.035f + Rand01() * 0.032f;
        p.rot = { Rand01() * 6.28f, Rand01() * 6.28f, Rand01() * 6.28f };
        p.avel = { (Rand01() - 0.5f) * 10.0f, (Rand01() - 0.5f) * 10.0f, (Rand01() - 0.5f) * 10.0f };
    }

    void SpawnStream(Vector3 o, Vector3 d, Vector3 r, Vector3 u)
    {
        auto& p = AllocFire();
        float ox = (Rand01() - 0.5f) * 0.23f;
        float oy = (Rand01() - 0.5f) * 0.23f;
        float sp = 5.4f + Rand01() * 2.6f;
        p.alive = true; p.kind = 0; p.groundHit = false;
        p.pos = { o.x + (Rand01() - 0.5f) * 0.07f, o.y + (Rand01() - 0.5f) * 0.07f, o.z + (Rand01() - 0.5f) * 0.07f };
        p.vel = {
            (d.x + r.x * ox + u.x * oy) * sp,
            (d.y + r.y * ox + u.y * oy) * sp,
            (d.z + r.z * ox + u.z * oy) * sp
        };
        p.life = 0.54f + Rand01() * 0.36f; p.age = 0.0f;
        p.baseSize = (Rand01() < 0.34f) ? (0.12f + Rand01() * 0.055f) : (0.062f + Rand01() * 0.050f);
        p.rot = { Rand01() * 6.28f, Rand01() * 6.28f, Rand01() * 6.28f };
        p.avel = { (Rand01() - 0.5f) * 11.0f, (Rand01() - 0.5f) * 11.0f, (Rand01() - 0.5f) * 11.0f };
    }

    void SpawnEmber(Vector3 o, Vector3 d, Vector3 r, Vector3 u)
    {
        auto& p = AllocFire();
        float ox = (Rand01() - 0.5f) * 0.60f;
        float oy = (Rand01() - 0.3f) * 0.48f;
        float sp = 4.2f + Rand01() * 3.8f;
        p.alive = true; p.kind = 2; p.groundHit = false;
        p.pos = o;
        p.vel = {
            (d.x + r.x * ox + u.x * oy) * sp,
            (d.y + r.y * ox + u.y * oy) * sp + 0.85f,
            (d.z + r.z * ox + u.z * oy) * sp
        };
        p.life = 0.55f + Rand01() * 0.55f; p.age = 0.0f;
        p.baseSize = 0.028f + Rand01() * 0.022f;
        p.rot = { Rand01() * 6.28f, Rand01() * 6.28f, Rand01() * 6.28f };
        p.avel = { (Rand01() - 0.5f) * 14.0f, (Rand01() - 0.5f) * 14.0f, (Rand01() - 0.5f) * 14.0f };
    }

    void SpawnLinger(float x, float z)
    {
        auto& p = AllocFire();
        p.alive = true; p.kind = 3; p.groundHit = true;
        p.pos = { x + (Rand01() - 0.5f) * 0.16f, floorY + 0.03f, z + (Rand01() - 0.5f) * 0.16f };
        p.vel = { (Rand01() - 0.5f) * 0.15f, 0.08f + Rand01() * 0.16f, (Rand01() - 0.5f) * 0.15f };
        p.life = 0.70f + Rand01() * 0.65f; p.age = 0.0f;
        p.baseSize = 0.065f + Rand01() * 0.055f;
        p.rot = { Rand01() * 6.28f, Rand01() * 6.28f, Rand01() * 6.28f };
        p.avel = { (Rand01() - 0.5f) * 6.0f, (Rand01() - 0.5f) * 6.0f, (Rand01() - 0.5f) * 6.0f };
    }

    void SpawnSmoke(Vector3 o, Vector3 v, float sc)
    {
        auto& s = AllocSmoke();
        s.alive = true;
        s.pos = { o.x + (Rand01() - 0.5f) * 0.14f, o.y + Rand01() * 0.08f, o.z + (Rand01() - 0.5f) * 0.14f };
        s.vel = { v.x + (Rand01() - 0.5f) * 0.65f, v.y + 0.85f + Rand01() * 0.85f, v.z + (Rand01() - 0.5f) * 0.65f };
        s.life = 0.60f + Rand01() * 0.52f; s.age = 0.0f;
        s.baseSize = sc * (0.68f + Rand01() * 0.38f);
        float c = Rand01();
        s.colorIdx = (c < 0.45f) ? 0 : ((c < 0.78f) ? 1 : 2);
        s.rot = { Rand01() * 6.28f, Rand01() * 6.28f, Rand01() * 6.28f };
        s.avel = { (Rand01() - 0.5f) * 3.5f, (Rand01() - 0.5f) * 3.5f, (Rand01() - 0.5f) * 3.5f };
    }
};

// ============================================================================
// Unified Scene Skill + Dragon Breath Voxel VFX System (Persistent Instanced)
// Supports Ibuki (Benitsuki Slash / Oni Burst), Hilde (Blade Cleave / Azure Cross),
// and Dragon Breaths (Fire / Ice / Poison / Dark) in 1..8 instanced draw calls!
// ============================================================================
enum SceneVfxKind
{
    SVFX_BENITSUKI_SLASH = 0,
    SVFX_ONI_BURST_1X3 = 1,
    SVFX_ONI_BURST_3X3 = 2,
    SVFX_ONI_BURST_5X5 = 3,
    SVFX_ONI_BURST_9X9 = 4,
    SVFX_BLADE_CLEAVE = 5,
    SVFX_AZURE_CROSS = 6,
    SVFX_FIRE_BREATH = 7,
    SVFX_ICE_BREATH = 8,
    SVFX_POISON_BREATH = 9,
    SVFX_DARK_BREATH = 10,
    SVFX_COUNT = 11
};

static inline bool IsOniSpearVfx(int kind)
{
    return kind >= SVFX_ONI_BURST_1X3 && kind <= SVFX_ONI_BURST_9X9;
}

static inline const char* GetSceneVfxName(int kind)
{
    static const char* kNames[SVFX_COUNT] = {
        "Benitsuki Slash (Ibuki)",
        "Oni Spear Lv1: 1x3 (Ibuki)",
        "Oni Spear Lv2: 3x3 (Ibuki)",
        "Oni Spear Lv3: 5x5 (Ibuki)",
        "Oni Spear Lv4: 9x9 (Ibuki)",
        "Blade Cleave (Hilde)",
        "Azure Cross (Hilde)",
        "Dragon Fire Breath",
        "Dragon Ice Breath",
        "Dragon Poison Breath",
        "Dragon Dark Breath"
    };
    return kNames[((kind % SVFX_COUNT) + SVFX_COUNT) % SVFX_COUNT];
}

static inline int ParseSceneVfxKind(const std::string& arg)
{
    if (arg == "benitsuki" || arg == "benitsuki_slash") return SVFX_BENITSUKI_SLASH;
    if (arg == "oni" || arg == "oni_burst" || arg == "oni_burst_1x3" || arg == "oni1" || arg == "oni1x3" || arg == "spear1") return SVFX_ONI_BURST_1X3;
    if (arg == "oni_burst_3x3" || arg == "oni3" || arg == "oni3x3" || arg == "spear3") return SVFX_ONI_BURST_3X3;
    if (arg == "oni_burst_5x5" || arg == "oni5" || arg == "oni5x5" || arg == "spear5") return SVFX_ONI_BURST_5X5;
    if (arg == "oni_burst_9x9" || arg == "oni9" || arg == "oni9x9" || arg == "spear9") return SVFX_ONI_BURST_9X9;
    if (arg == "cleave" || arg == "blade_cleave") return SVFX_BLADE_CLEAVE;
    if (arg == "cross" || arg == "azure_cross") return SVFX_AZURE_CROSS;
    if (arg == "fire" || arg == "fire_breath") return SVFX_FIRE_BREATH;
    if (arg == "ice" || arg == "ice_breath") return SVFX_ICE_BREATH;
    if (arg == "poison" || arg == "poison_breath") return SVFX_POISON_BREATH;
    if (arg == "dark" || arg == "dark_breath") return SVFX_DARK_BREATH;
    return -1;
}

class SceneVfxController
{
public:
    struct SkillVoxel
    {
        bool alive = false;
        bool lit = false;
        uint8_t motionMode = 0; // 0=ballistic, 1=erupting spear segment, 2=ground seal
        int colorIdx = 0;       // 0..4 (unlit) or 0..2 (lit smoke)
        Vector3 pos{};
        Vector3 vel{};
        Vector3 rot{};
        Vector3 avel{};
        Vector3 scale{ 0.08f, 0.08f, 0.08f };
        float age = 0.0f;
        float life = 0.5f;
        float gravity = 0.0f;
        float drag = 2.0f;
        float yStart = 0.0f;
        float yPeak = 0.0f;
    };

    struct OniSpearSpec
    {
        int rows = 3;
        int cols = 1;
        float duration = 1.95f;
        float startT = 0.08f;
        float rowStepT = 0.17f;
        float activeWindowT = 0.44f;
        float spearLife = 0.96f;
    };

    static OniSpearSpec GetOniSpearSpec(int vfxKind)
    {
        switch (vfxKind)
        {
        case SVFX_ONI_BURST_3X3: return { 3, 3, 2.15f, 0.08f, 0.165f, 0.46f, 1.18f };
        case SVFX_ONI_BURST_5X5: return { 5, 5, 2.45f, 0.06f, 0.115f, 0.42f, 1.24f };
        case SVFX_ONI_BURST_9X9: return { 9, 9, 2.95f, 0.05f, 0.072f, 0.36f, 1.38f };
        case SVFX_ONI_BURST_1X3:
        default:                 return { 3, 1, 2.00f, 0.08f, 0.165f, 0.46f, 1.15f };
        }
    }

    struct GlowSprite
    {
        Vector3 pos{};
        float size = 0.5f;
        Color tint{};
    };

    int kind = SVFX_BENITSUKI_SLASH;
    bool active = false;
    bool looping = true;
    float elapsed = 0.0f;
    float duration = 2.2f;

    Vector3 lightPos0{};
    Vector3 lightCol0{};
    float lightPow0 = 0.0f;
    Vector3 lightPos1{};
    Vector3 lightCol1{};
    float lightPow1 = 0.0f;
    int activeVoxelCount = 0;
    int lastDrawCalls = 0;
    int lastGlowCount = 0;

    void Init()
    {
        if (initialized_) return;
        breath_.Init();
        cubeMesh_ = GenMeshCube(1.0f, 1.0f, 1.0f);
        cubeMat_ = LoadMaterialDefault();
        glowTex_ = MakeGlowTex(64);
        voxels_.resize(8192);
        for (int i = 0; i < 5; ++i)
        {
            unlitBuckets_[i].reserve(2048);
            unlitBufs_[i].Reserve(2048);
        }
        for (int i = 0; i < 3; ++i)
        {
            litBuckets_[i].reserve(1024);
            litBufs_[i].Reserve(1024);
        }
        initialized_ = true;
    }

    void Unload()
    {
        if (!initialized_) return;
        breath_.Unload();
        for (int i = 0; i < 5; ++i) unlitBufs_[i].Unload();
        for (int i = 0; i < 3; ++i) litBufs_[i].Unload();
        UnloadMesh(cubeMesh_);
        cubeMat_.shader.id = rlGetShaderIdDefault();
        UnloadMaterial(cubeMat_);
        if (glowTex_.id > 0) UnloadTexture(glowTex_);
        initialized_ = false;
    }

    void Trigger(int newKind, bool loopMode = true, uint32_t seed = 202612u)
    {
        kind = ((newKind % SVFX_COUNT) + SVFX_COUNT) % SVFX_COUNT;
        active = true;
        looping = loopMode;
        elapsed = 0.0f;
        if (IsBreath()) duration = 3.5f;
        else if (IsOniSpearVfx(kind)) duration = GetOniSpearSpec(kind).duration;
        else duration = 1.95f;
        rng_ = seed;
        for (auto& v : voxels_) v.alive = false;
        cursor_ = 0;
        spawnAcc_ = 0.0f;
        pillarStage_ = 0;
        slashImpactDone_ = false;
        glows_.clear();
        lightPow0 = lightPow1 = 0.0f;
        activeVoxelCount = 0;
        lastDrawCalls = 0;
        lastGlowCount = 0;
        if (IsBreath())
        {
            breath_.presetIdx = kind - SVFX_FIRE_BREATH;
            breath_.Reset(seed);
        }
    }

    void Stop()
    {
        active = false;
        for (auto& v : voxels_) v.alive = false;
        glows_.clear();
        breath_.Reset();
        lightPow0 = lightPow1 = 0.0f;
        activeVoxelCount = 0;
        lastDrawCalls = 0;
        lastGlowCount = 0;
    }

    bool IsBreath() const { return kind >= SVFX_FIRE_BREATH && kind <= SVFX_DARK_BREATH; }

    // Advance deterministically to a specific normalized fraction [0..1] for crisp CLI verification captures
    void SimulateToFraction(Vector3 casterPos, float casterYawDeg, float frac, int vfxKind)
    {
        Trigger(vfxKind, true, 202612u);
        float targetT = std::clamp(frac, 0.0f, 1.0f) * duration;
        const float dt = 0.02f;
        int steps = std::max(1, static_cast<int>(std::ceil(targetT / dt)));
        float stepDt = (targetT > 0.001f) ? (targetT / steps) : dt;
        for (int i = 0; i < steps; ++i)
        {
            Step(stepDt, casterPos, casterYawDeg);
        }
    }

    void Step(float dt, Vector3 casterPos, float casterYawDeg)
    {
        if (!initialized_ || !active)
        {
            lightPow0 = lightPow1 = 0.0f;
            return;
        }
        dt = std::clamp(dt, 0.001f, 0.05f);
        elapsed += dt;
        if (elapsed >= duration)
        {
            if (looping)
            {
                Trigger(kind, true, rng_ ^ 0x9E3779B9u);
            }
            else
            {
                Stop();
                return;
            }
        }

        float yr = casterYawDeg * DEG2RAD;
        // GLB characters face +Z at rotY=0; RotateY(yr) sends (0,0,1) -> (sin(yr), 0, cos(yr))
        Vector3 fwd = { std::sin(yr), 0.0f, std::cos(yr) };
        Vector3 right = { std::cos(yr), 0.0f, -std::sin(yr) };
        Vector3 up = { 0.0f, 1.0f, 0.0f };

        if (IsBreath())
        {
            breath_.presetIdx = kind - SVFX_FIRE_BREATH;
            breath_.floorY = casterPos.y;
            Vector3 muzzle = Vector3Add(casterPos, Vector3Add(Vector3Scale(fwd, 0.36f), { 0.0f, 0.92f, 0.0f }));
            Vector3 aimDir = Vector3Normalize(Vector3Add(Vector3Scale(fwd, 1.0f), { 0.0f, -0.22f, 0.0f }));
            breath_.Step(dt, muzzle, aimDir, elapsed, duration, true);
            lightPos0 = breath_.mouthLightPos;
            lightCol0 = breath_.mouthLightColor;
            lightPow0 = breath_.mouthLightPower;
            lightPos1 = breath_.groundLightPos;
            lightCol1 = breath_.groundLightColor;
            lightPow1 = breath_.groundLightPower;
            return;
        }

        glows_.clear();
        const float tNorm = elapsed / duration;
        Vector3 chest = Vector3Add(casterPos, { 0.0f, 0.78f, 0.0f });

        // Palette selection matching Ibuki & Hilde official reference palettes
        static const Color kOniCols[5]  = { {255,204,213,255}, {255,77,109,255}, {217,22,56,255}, {138,12,36,255}, {26,10,20,255} };
        static const Color kOniDark[3]  = { {43,18,32,255}, {26,10,20,255}, {15,6,12,255} };
        static const Color kHeroCols[5] = { {255,255,255,255}, {200,246,255,255}, {72,216,255,255}, {26,164,230,255}, {22,90,150,255} };
        static const Color kHeroMist[3] = { {216,240,255,255}, {158,200,230,255}, {98,142,176,255} };
        bool isHero = (kind == SVFX_BLADE_CLEAVE || kind == SVFX_AZURE_CROSS);
        for (int i = 0; i < 5; ++i) curUnlitCols_[i] = isHero ? kHeroCols[i] : kOniCols[i];
        for (int i = 0; i < 3; ++i) curLitCols_[i] = isHero ? kHeroMist[i] : kOniDark[i];

        float flicker = 0.88f + 0.22f * std::sin(elapsed * 42.0f);

        if (kind == SVFX_BENITSUKI_SLASH)
        {
            // Phase 1 (0..0.28): Crimson-black oni charge aura around caster
            // Phase 2 (0.28..0.76): Giant crimson crescent wave "Benitsuki" rockets forward
            // Phase 3 (0.76..1.0): Impact burst & lingering dark embers
            if (tNorm < 0.28f)
            {
                float cf = tNorm / 0.28f;
                spawnAcc_ += dt * (65.0f + 110.0f * cf);
                while (spawnAcc_ >= 1.0f)
                {
                    spawnAcc_ -= 1.0f;
                    float ang = Rand01() * 2.0f * PI;
                    float r = 0.45f + Rand01() * 0.75f;
                    Vector3 p = Vector3Add(chest, { std::cos(ang) * r, (Rand01() - 0.3f) * 0.9f, std::sin(ang) * r });
                    Vector3 v = Vector3Scale(Vector3Subtract(chest, p), 3.1f);
                    SpawnVox(p, v, { 0.07f, 0.07f, 0.07f }, (Rand01() < 0.35f) ? 4 : ((Rand01() < 0.55f) ? 2 : 1), 0.24f, false, 0.0f, 0.8f);
                }
                lightPos0 = chest;
                lightCol0 = { 1.0f, 0.16f, 0.30f };
                lightPow0 = 1.6f * cf * flicker;
                lightPow1 = 0.0f;
                glows_.push_back({ chest, 0.85f + 0.9f * cf, { 255, 65, 95, static_cast<unsigned char>(165 * cf) } });
            }
            else if (tNorm < 0.78f)
            {
                float sf = (tNorm - 0.28f) / 0.50f;
                float dist = 0.6f + sf * 3.6f;
                Vector3 waveCenter = Vector3Add(chest, Vector3Scale(fwd, dist));
                // Build crisp 3D crescent blade arc from rotated voxel segments
                const int arcSteps = 17;
                for (int k = 0; k < arcSteps; ++k)
                {
                    float u = -1.0f + 2.0f * (static_cast<float>(k) / (arcSteps - 1));
                    float ang = u * 1.18f;
                    float rad = 1.25f + 0.30f * sf;
                    Vector3 localOff = Vector3Add(
                        Vector3Scale(fwd, std::cos(ang) * rad * 0.65f - 0.35f),
                        Vector3Add(Vector3Scale(right, std::sin(ang) * rad), Vector3Scale(up, std::sin(ang) * 0.36f)));
                    Vector3 p = Vector3Add(waveCenter, localOff);
                    float thickness = (1.0f - std::fabs(u) * 0.48f);
                    int cIdx = (std::fabs(u) < 0.30f) ? 0 : ((std::fabs(u) < 0.62f) ? 1 : ((std::fabs(u) < 0.85f) ? 2 : 4));
                    SpawnVox(p, Vector3Scale(fwd, 1.4f), { 0.20f * thickness, 0.15f * thickness, 0.34f * thickness }, cIdx, 0.105f, false, 0.0f, 1.0f);
                }
                // Trailing oni sparks + dark smoke
                spawnAcc_ += dt * 210.0f;
                while (spawnAcc_ >= 1.0f)
                {
                    spawnAcc_ -= 1.0f;
                    float side = (Rand01() - 0.5f) * 2.1f;
                    Vector3 p = Vector3Add(waveCenter, Vector3Add(Vector3Scale(right, side), { 0.0f, (Rand01() - 0.5f) * 0.6f, 0.0f }));
                    Vector3 v = Vector3Add(Vector3Scale(fwd, -1.6f - Rand01() * 1.5f), { (Rand01() - 0.5f) * 1.4f, 0.5f + Rand01() * 1.3f, (Rand01() - 0.5f) * 1.4f });
                    bool dark = (Rand01() < 0.30f);
                    SpawnVox(p, v, dark ? Vector3{ 0.12f, 0.12f, 0.12f } : Vector3{ 0.08f, 0.08f, 0.08f },
                        dark ? (static_cast<int>(Rand01() * 3) % 3) : (1 + (static_cast<int>(Rand01() * 4) % 4)),
                        0.32f + Rand01() * 0.24f, dark, dark ? -0.4f : 2.2f, 2.2f);
                }
                lightPos0 = chest;
                lightCol0 = { 1.0f, 0.15f, 0.28f };
                lightPow0 = 1.1f * (1.0f - sf * 0.5f);
                lightPos1 = waveCenter;
                lightCol1 = { 1.0f, 0.22f, 0.36f };
                lightPow1 = 2.4f * flicker;
                glows_.push_back({ waveCenter, 2.2f, { 255, 68, 102, 185 } });
                glows_.push_back({ Vector3Add(waveCenter, Vector3Scale(right, 0.55f)), 1.35f, { 255, 195, 210, 145 } });
                glows_.push_back({ Vector3Add(waveCenter, Vector3Scale(right, -0.55f)), 1.35f, { 215, 20, 52, 145 } });
            }
            else
            {
                Vector3 imp = Vector3Add(chest, Vector3Scale(fwd, 4.1f));
                if (!slashImpactDone_)
                {
                    slashImpactDone_ = true;
                    for (int k = 0; k < 46; ++k)
                    {
                        float a = Rand01() * 2.0f * PI;
                        float sp = 2.0f + Rand01() * 4.2f;
                        Vector3 v = { std::cos(a) * sp, 1.0f + Rand01() * 3.4f, std::sin(a) * sp };
                        SpawnVox(imp, v, { 0.095f, 0.095f, 0.095f }, static_cast<int>(Rand01() * 5) % 5, 0.38f + Rand01() * 0.25f, false, 6.2f, 1.8f);
                    }
                }
                float fade = 1.0f - (tNorm - 0.78f) / 0.22f;
                lightPos1 = imp;
                lightCol1 = { 1.0f, 0.20f, 0.34f };
                lightPow1 = 2.2f * fade;
                lightPow0 = 0.0f;
                glows_.push_back({ imp, 2.5f * fade + 0.5f, { 255, 95, 125, static_cast<unsigned char>(190 * fade) } });
            }
        }
        else if (IsOniSpearVfx(kind))
        {
            // 4-Tier Ground-Summoned Oni Spear Barrage (1x3 / 3x3 / 5x5 / 9x9)
            // Erupts sequentially row-by-row from near to far aligned to the 1.0m tactical grid!
            const OniSpearSpec spec = GetOniSpearSpec(kind);
            const float firstDist = 1.25f;
            const float tileStep = 1.0f;
            const int halfCol = spec.cols / 2;

            // Trigger each forward row sequentially as the demonic wave advances
            for (int r = 0; r < spec.rows; ++r)
            {
                const float triggerT = spec.startT + r * spec.rowStepT;
                if (tNorm >= triggerT && pillarStage_ <= r)
                {
                    pillarStage_ = r + 1;
                    const float rowDist = firstDist + r * tileStep;
                    for (int c = -halfCol; c <= halfCol; ++c)
                    {
                        Vector3 cellBase = Vector3Add(
                            casterPos,
                            Vector3Add(Vector3Scale(fwd, rowDist), Vector3Scale(right, static_cast<float>(c) * tileStep)));

                        // Slight organic per-spear height/tilt/yaw variation so 9x9 reads as a fierce crimson spear forest
                        float hScale = 0.92f + Rand01() * 0.24f;
                        float sYaw = yr + (Rand01() - 0.5f) * 0.65f;
                        float tiltX = (Rand01() - 0.5f) * 0.11f;
                        float tiltZ = (Rand01() - 0.5f) * 0.11f;
                        Vector3 spearRot = { tiltX, sYaw, tiltZ };
                        float sLife = spec.spearLife * (0.94f + Rand01() * 0.12f);

                        // 1. Glowing ground fissure / magic tile seal
                        SpawnGroundSeal(
                            { cellBase.x, cellBase.y + 0.035f, cellBase.z },
                            { 0.56f, 0.045f, 0.56f },
                            { 0.0f, yr, 0.0f },
                            3,
                            sLife * 0.88f);

                        // 2. 8-part upright tapered voxel oni spear thrusting violently upward from underground!
                        const float sink = 1.25f * hScale;
                        auto addPart = [&](float yOff, Vector3 sc, int cIdx) {
                            float yPeak = cellBase.y + yOff * hScale;
                            SpawnSpearPart(
                                { cellBase.x, yPeak - sink, cellBase.z },
                                yPeak - sink,
                                yPeak,
                                { sc.x, sc.y * hScale, sc.z },
                                spearRot,
                                cIdx,
                                sLife);
                        };
                        addPart(0.36f, { 0.11f, 0.72f, 0.11f }, 4); // obsidian lower shaft
                        addPart(0.88f, { 0.13f, 0.42f, 0.13f }, 3); // deep crimson upper shaft
                        addPart(1.14f, { 0.21f, 0.14f, 0.21f }, 2); // crimson collar ring
                        addPart(1.24f, { 0.30f, 0.095f, 0.095f }, 3); // cross barb X
                        addPart(1.24f, { 0.095f, 0.095f, 0.30f }, 3); // cross barb Z
                        addPart(1.56f, { 0.18f, 0.56f, 0.18f }, 1); // vivid crimson main spear blade
                        addPart(1.94f, { 0.12f, 0.38f, 0.12f }, 0); // glowing pink-white tapered blade
                        addPart(2.22f, { 0.065f, 0.26f, 0.065f }, 0); // razor spear tip

                        // 3. Erupting crimson sparks & dark demonic soil/smoke chunks at each spear base (32 voxels/cell)
                        for (int k = 0; k < 32; ++k)
                        {
                            float a = Rand01() * 2.0f * PI;
                            float rad = 0.08f + Rand01() * 0.38f;
                            float h = Rand01() * 0.28f;
                            Vector3 p = Vector3Add(cellBase, { std::cos(a) * rad, h + 0.08f, std::sin(a) * rad });
                            bool dark = (k % 4 == 0);
                            float outSpd = dark ? (0.45f + Rand01() * 0.85f) : (0.55f + Rand01() * 1.15f);
                            float upSpd = dark ? (2.2f + Rand01() * 2.5f) : (3.2f + Rand01() * 4.1f);
                            Vector3 v = { std::cos(a) * outSpd, upSpd, std::sin(a) * outSpd };
                            SpawnVox(
                                p, v,
                                dark ? Vector3{ 0.14f, 0.16f, 0.14f } : Vector3{ 0.095f, 0.18f, 0.095f },
                                dark ? (k % 3) : (k % 5),
                                0.42f + Rand01() * 0.26f,
                                dark,
                                dark ? 2.4f : 3.2f,
                                1.5f);
                        }
                    }
                }
            }

            // Active wavefront glows (fill-rate-capped per row) + advancing dynamic point light + rising embers
            float pPow = 0.0f;
            Vector3 latestP = Vector3Add(casterPos, Vector3Scale(fwd, firstDist + tileStep));
            const int glowsPerRow = (spec.cols <= 1) ? 1 : ((spec.cols <= 3) ? 2 : ((spec.cols <= 5) ? 3 : 4));
            const float rowHalfSpan = static_cast<float>(halfCol) * tileStep;
            const float emberRatePerRow = (spec.cols <= 1) ? 85.0f : ((spec.cols <= 3) ? 130.0f : ((spec.cols <= 5) ? 165.0f : 195.0f));

            for (int r = 0; r < spec.rows; ++r)
            {
                const float triggerT = spec.startT + r * spec.rowStepT;
                const float ageT = tNorm - triggerT;
                if (ageT >= 0.0f && ageT < spec.activeWindowT)
                {
                    float f = 1.0f - ageT / spec.activeWindowT;
                    float rowDist = firstDist + r * tileStep;
                    Vector3 rowCenter = Vector3Add(casterPos, Vector3Scale(fwd, rowDist));
                    latestP = Vector3Add(rowCenter, { 0.0f, 1.25f, 0.0f });
                    pPow = std::max(pPow, 2.75f * f);

                    // Spread compact additive glows across the active row (max ~24 billboards even at 9x9!)
                    for (int g = 0; g < glowsPerRow; ++g)
                    {
                        float u = (glowsPerRow == 1) ? 0.0f : (-1.0f + 2.0f * (static_cast<float>(g) / (glowsPerRow - 1)));
                        Vector3 gPos = Vector3Add(rowCenter, Vector3Add(Vector3Scale(right, u * rowHalfSpan * 0.85f), { 0.0f, 0.85f, 0.0f }));
                        float gSize = (spec.cols >= 5 ? 2.65f : 2.15f) * f + 0.45f;
                        glows_.push_back({ gPos, gSize, { 255, 58, 92, static_cast<unsigned char>(175 * f) } });
                    }

                    // Rising crimson sparks streaming up along the active spear row
                    spawnAcc_ += dt * emberRatePerRow * f;
                    while (spawnAcc_ >= 1.0f)
                    {
                        spawnAcc_ -= 1.0f;
                        float lat = (spec.cols == 1) ? ((Rand01() - 0.5f) * 0.65f) : ((Rand01() * 2.0f - 1.0f) * (rowHalfSpan + 0.35f));
                        float jitterF = (Rand01() - 0.5f) * 0.55f;
                        Vector3 p = Vector3Add(rowCenter, Vector3Add(Vector3Scale(right, lat), Vector3Add(Vector3Scale(fwd, jitterF), { 0.0f, 0.2f + Rand01() * 1.9f, 0.0f })));
                        SpawnVox(p, { 0.0f, 2.5f + Rand01() * 2.1f, 0.0f }, { 0.095f, 0.16f, 0.095f }, static_cast<int>(Rand01() * 4) % 4, 0.24f, false, 0.0f, 1.4f);
                    }
                }
            }

            lightPos0 = chest;
            lightCol0 = { 1.0f, 0.18f, 0.32f };
            lightPow0 = 1.15f * (1.0f - tNorm * 0.7f);
            lightPos1 = latestP;
            lightCol1 = { 1.0f, 0.16f, 0.30f };
            lightPow1 = pPow * flicker;
        }
        else if (kind == SVFX_BLADE_CLEAVE)
        {
            // Hilde's silver-azure sweeping horizontal slash wave
            if (tNorm < 0.22f)
            {
                float cf = tNorm / 0.22f;
                lightPos0 = chest;
                lightCol0 = { 0.36f, 0.88f, 1.0f };
                lightPow0 = 1.5f * cf;
                lightPow1 = 0.0f;
                glows_.push_back({ Vector3Add(chest, Vector3Scale(right, 0.35f)), 0.7f + 0.8f * cf, { 170, 245, 255, static_cast<unsigned char>(180 * cf) } });
            }
            else if (tNorm < 0.78f)
            {
                float sf = (tNorm - 0.22f) / 0.56f;
                float dist = 0.55f + sf * 3.8f;
                Vector3 center = Vector3Add(chest, Vector3Scale(fwd, dist));
                const int segs = 15;
                for (int k = 0; k < segs; ++k)
                {
                    float u = -1.0f + 2.0f * (static_cast<float>(k) / (segs - 1));
                    float ang = u * 1.25f;
                    float rad = 1.30f + 0.35f * sf;
                    Vector3 off = Vector3Add(Vector3Scale(fwd, std::cos(ang) * rad * 0.55f - 0.25f), Vector3Scale(right, std::sin(ang) * rad));
                    Vector3 p = Vector3Add(center, off);
                    float th = 1.0f - std::fabs(u) * 0.50f;
                    int cIdx = (std::fabs(u) < 0.35f) ? 0 : ((std::fabs(u) < 0.65f) ? 1 : ((std::fabs(u) < 0.85f) ? 2 : 3));
                    SpawnVox(p, Vector3Scale(fwd, 1.5f), { 0.14f * th, 0.075f * th, 0.24f * th }, cIdx, 0.06f, false, 0.0f, 1.0f);
                }
                spawnAcc_ += dt * 195.0f;
                while (spawnAcc_ >= 1.0f)
                {
                    spawnAcc_ -= 1.0f;
                    float side = (Rand01() - 0.5f) * 2.4f;
                    Vector3 p = Vector3Add(center, Vector3Add(Vector3Scale(right, side), { 0.0f, (Rand01() - 0.5f) * 0.35f, 0.0f }));
                    Vector3 v = Vector3Add(Vector3Scale(fwd, -1.8f), { (Rand01() - 0.5f) * 1.8f, 0.35f + Rand01() * 1.1f, (Rand01() - 0.5f) * 1.8f });
                    bool mist = (Rand01() < 0.28f);
                    SpawnVox(p, v, mist ? Vector3{ 0.10f, 0.10f, 0.10f } : Vector3{ 0.065f, 0.065f, 0.065f },
                        mist ? (static_cast<int>(Rand01() * 3) % 3) : (static_cast<int>(Rand01() * 4) % 4),
                        0.32f + Rand01() * 0.22f, mist, 1.0f, 2.2f);
                }
                lightPos0 = chest;
                lightCol0 = { 0.35f, 0.86f, 1.0f };
                lightPow0 = 1.0f * (1.0f - sf * 0.6f);
                lightPos1 = center;
                lightCol1 = { 0.32f, 0.88f, 1.0f };
                lightPow1 = 2.4f * flicker;
                glows_.push_back({ center, 2.1f, { 120, 232, 255, 185 } });
                glows_.push_back({ Vector3Add(center, Vector3Scale(right, 0.7f)), 1.25f, { 235, 252, 255, 155 } });
                glows_.push_back({ Vector3Add(center, Vector3Scale(right, -0.7f)), 1.25f, { 62, 196, 255, 155 } });
            }
            else
            {
                float fade = 1.0f - (tNorm - 0.78f) / 0.22f;
                Vector3 imp = Vector3Add(chest, Vector3Scale(fwd, 4.2f));
                lightPos1 = imp;
                lightCol1 = { 0.35f, 0.88f, 1.0f };
                lightPow1 = 1.8f * fade;
                lightPow0 = 0.0f;
                glows_.push_back({ imp, 2.2f * fade + 0.3f, { 165, 244, 255, static_cast<unsigned char>(180 * fade) } });
            }
        }
        else if (kind == SVFX_AZURE_CROSS)
        {
            // Hilde's dual diagonal intersecting X-shaped azure slash waves!
            float sf = std::clamp((tNorm - 0.12f) / 0.64f, 0.0f, 1.0f);
            float dist = 0.6f + sf * 3.4f;
            Vector3 center = Vector3Add(chest, Vector3Scale(fwd, dist));
            if (tNorm >= 0.12f && tNorm < 0.76f)
            {
                for (int arm = 0; arm < 2; ++arm)
                {
                    float sgn = (arm == 0) ? 1.0f : -1.0f;
                    for (int k = -7; k <= 7; ++k)
                    {
                        float u = static_cast<float>(k) / 7.0f;
                        float span = 1.25f + 0.28f * sf;
                        Vector3 off = Vector3Add(
                            Vector3Scale(right, u * span),
                            Vector3Add(Vector3Scale(up, u * span * 0.82f * sgn), Vector3Scale(fwd, (1.0f - std::fabs(u)) * 0.42f)));
                        Vector3 p = Vector3Add(center, off);
                        float th = 1.0f - std::fabs(u) * 0.42f;
                        int cIdx = (std::fabs(u) < 0.28f) ? 0 : ((std::fabs(u) < 0.62f) ? 1 : 2);
                        SpawnVox(p, Vector3Scale(fwd, 1.4f), { 0.17f * th, 0.17f * th, 0.26f * th }, cIdx, 0.105f, false, 0.0f, 1.0f);
                    }
                }
                spawnAcc_ += dt * 185.0f;
                while (spawnAcc_ >= 1.0f)
                {
                    spawnAcc_ -= 1.0f;
                    Vector3 p = Vector3Add(center, { (Rand01() - 0.5f) * 1.4f, (Rand01() - 0.5f) * 1.2f, (Rand01() - 0.5f) * 1.4f });
                    Vector3 v = { (Rand01() - 0.5f) * 2.4f, (Rand01() - 0.3f) * 2.0f, (Rand01() - 0.5f) * 2.4f };
                    SpawnVox(p, v, { 0.068f, 0.068f, 0.068f }, static_cast<int>(Rand01() * 4) % 4, 0.35f + Rand01() * 0.2f, false, 1.8f, 2.0f);
                }
                lightPos0 = chest;
                lightCol0 = { 0.35f, 0.88f, 1.0f };
                lightPow0 = 1.1f * (1.0f - sf * 0.5f);
                lightPos1 = center;
                lightCol1 = { 0.42f, 0.92f, 1.0f };
                lightPow1 = 2.6f * flicker;
                glows_.push_back({ center, 2.35f, { 150, 240, 255, 200 } });
            }
            else if (tNorm >= 0.76f)
            {
                if (!slashImpactDone_)
                {
                    slashImpactDone_ = true;
                    for (int k = 0; k < 52; ++k)
                    {
                        float a = Rand01() * 2.0f * PI;
                        float sp = 2.2f + Rand01() * 3.8f;
                        Vector3 v = { std::cos(a) * sp, (Rand01() - 0.2f) * 3.8f, std::sin(a) * sp };
                        SpawnVox(center, v, { 0.085f, 0.085f, 0.085f }, static_cast<int>(Rand01() * 4) % 4, 0.38f + Rand01() * 0.22f, false, 4.2f, 1.8f);
                    }
                }
                float fade = 1.0f - (tNorm - 0.76f) / 0.24f;
                lightPos1 = center;
                lightCol1 = { 0.42f, 0.92f, 1.0f };
                lightPow1 = 2.4f * fade;
                lightPow0 = 0.0f;
                glows_.push_back({ center, 2.8f * fade + 0.4f, { 195, 248, 255, static_cast<unsigned char>(210 * fade) } });
            }
        }

        // Integrate active skill voxel particles & structured ground-erupting spears
        for (auto& v : voxels_)
        {
            if (!v.alive) continue;
            v.age += dt;
            if (v.age >= v.life) { v.alive = false; continue; }
            if (v.motionMode == 1)
            {
                // Explosive ease-out upward thrust from underground -> menacing hover -> upward evaporate
                float t = v.age / v.life;
                if (t < 0.16f)
                {
                    float u = t / 0.16f;
                    float ease = 1.0f - (1.0f - u) * (1.0f - u) * (1.0f - u);
                    v.pos.y = v.yStart + (v.yPeak - v.yStart) * ease;
                }
                else if (t < 0.76f)
                {
                    float holdU = (t - 0.16f) / 0.60f;
                    v.pos.y = v.yPeak + holdU * 0.05f;
                }
                else
                {
                    float fadeU = (t - 0.76f) / 0.24f;
                    v.pos.y = v.yPeak + 0.05f + fadeU * 0.22f;
                }
            }
            else if (v.motionMode == 2)
            {
                // Ground fissure seal stays anchored on the tile surface
            }
            else
            {
                float dr = std::exp(-v.drag * dt);
                v.vel.x *= dr;
                v.vel.z *= dr;
                v.vel.y = v.vel.y * dr - v.gravity * dt;
                v.pos = Vector3Add(v.pos, Vector3Scale(v.vel, dt));
                v.rot = Vector3Add(v.rot, Vector3Scale(v.avel, dt));
            }
        }
    }

    void Draw(Shader& instStaticShader, int enableLitLoc, bool restoreLit, const Camera3D& cam)
    {
        if (!initialized_ || !active)
        {
            activeVoxelCount = 0;
            lastDrawCalls = 0;
            lastGlowCount = 0;
            return;
        }
        if (IsBreath())
        {
            int dummySkinLoc = -1;
            // Draw breath using instancedStatic shader (zero skinning overhead!)
            breath_.DrawVoxelsInstanced(instStaticShader, dummySkinLoc, enableLitLoc, restoreLit);
            breath_.DrawAdditiveGlows(cam);
            activeVoxelCount = 0;
            lastDrawCalls = 8;
            lastGlowCount = 0;
            return;
        }

        for (int i = 0; i < 5; ++i) unlitBuckets_[i].clear();
        for (int i = 0; i < 3; ++i) litBuckets_[i].clear();

        int drawnVox = 0;
        for (const auto& v : voxels_)
        {
            if (!v.alive) continue;
            float t = v.age / v.life;
            float sx = 1.0f, sy = 1.0f, sz = 1.0f;
            if (v.motionMode == 1)
            {
                // Spear segment stays razor-crisp until 76% life, then pinches & evaporates cleanly
                if (t < 0.08f)
                {
                    float u = t / 0.08f;
                    sx = sz = 0.55f + 0.45f * u;
                    sy = 0.70f + 0.30f * u;
                }
                else if (t >= 0.76f)
                {
                    float fade = std::max(0.0f, 1.0f - (t - 0.76f) / 0.24f);
                    sx = sz = fade;
                    sy = 0.55f + 0.45f * fade;
                }
                if (sx < 0.04f) continue;
            }
            else if (v.motionMode == 2)
            {
                float sFade = (t < 0.12f) ? (t / 0.12f) : ((t < 0.74f) ? 1.0f : std::max(0.0f, 1.0f - (t - 0.74f) / 0.26f));
                if (sFade < 0.04f) continue;
                sx = sz = sFade;
                sy = 1.0f;
            }
            else
            {
                float sFade = (t < 0.15f) ? (0.65f + (t / 0.15f) * 0.35f) : (1.0f - (t - 0.15f) / 0.85f);
                if (sFade < 0.04f) continue;
                sx = sy = sz = sFade;
            }

            Matrix m = MatrixMultiply(
                MatrixMultiply(MatrixScale(v.scale.x * sx, v.scale.y * sy, v.scale.z * sz), MatrixRotateXYZ(v.rot)),
                MatrixTranslate(v.pos.x, v.pos.y, v.pos.z));
            if (v.lit) litBuckets_[std::clamp(v.colorIdx, 0, 2)].push_back(MatrixToFloatV(m));
            else unlitBuckets_[std::clamp(v.colorIdx, 0, 4)].push_back(MatrixToFloatV(m));
            ++drawnVox;
        }

        int off = 0, on = 1;
        bool anyUnlit = false, anyLit = false;
        for (int i = 0; i < 5; ++i) if (!unlitBuckets_[i].empty()) { anyUnlit = true; break; }
        for (int i = 0; i < 3; ++i) if (!litBuckets_[i].empty()) { anyLit = true; break; }

        int vfxDC = 0;
        if (anyUnlit)
        {
            SetShaderValue(instStaticShader, enableLitLoc, &off, SHADER_UNIFORM_INT);
            InstancedDrawPass pass;
            pass.Begin(instStaticShader);
            for (int i = 0; i < 5; ++i)
            {
                if (unlitBuckets_[i].empty()) continue;
                unlitBufs_[i].UploadFloat16(unlitBuckets_[i], true);
                cubeMat_.maps[MATERIAL_MAP_DIFFUSE].color = curUnlitCols_[i];
                pass.DrawMeshPersistent(cubeMesh_, cubeMat_, unlitBufs_[i]);
                ++vfxDC;
            }
            pass.End();
        }
        if (anyLit)
        {
            SetShaderValue(instStaticShader, enableLitLoc, &on, SHADER_UNIFORM_INT);
            InstancedDrawPass pass;
            pass.Begin(instStaticShader);
            for (int i = 0; i < 3; ++i)
            {
                if (litBuckets_[i].empty()) continue;
                litBufs_[i].UploadFloat16(litBuckets_[i], true);
                cubeMat_.maps[MATERIAL_MAP_DIFFUSE].color = curLitCols_[i];
                pass.DrawMeshPersistent(cubeMesh_, cubeMat_, litBufs_[i]);
                ++vfxDC;
            }
            pass.End();
        }
        int litRestore = restoreLit ? 1 : 0;
        SetShaderValue(instStaticShader, enableLitLoc, &litRestore, SHADER_UNIFORM_INT);

        if (!glows_.empty() && glowTex_.id > 0)
        {
            rlDrawRenderBatchActive();
            rlDisableDepthMask();
            BeginBlendMode(BLEND_ADDITIVE);
            for (const auto& g : glows_)
            {
                DrawBillboard(cam, glowTex_, g.pos, g.size, g.tint);
            }
            rlDrawRenderBatchActive();
            EndBlendMode();
            rlEnableDepthMask();
        }

        activeVoxelCount = drawnVox;
        lastDrawCalls = vfxDC;
        lastGlowCount = static_cast<int>(glows_.size());
    }

private:
    bool initialized_ = false;
    BreathVfxSystem breath_;
    Mesh cubeMesh_{};
    Material cubeMat_{};
    Texture2D glowTex_{};
    std::vector<SkillVoxel> voxels_;
    std::vector<GlowSprite> glows_;
    std::vector<float16> unlitBuckets_[5];
    std::vector<float16> litBuckets_[3];
    PersistentInstanceBuffer unlitBufs_[5];
    PersistentInstanceBuffer litBufs_[3];
    Color curUnlitCols_[5]{};
    Color curLitCols_[3]{};
    size_t cursor_ = 0;
    float spawnAcc_ = 0.0f;
    int pillarStage_ = 0;
    bool slashImpactDone_ = false;
    uint32_t rng_ = 202612u;

    float Rand01()
    {
        rng_ += 0x6D2B79F5u;
        uint32_t t = rng_;
        t = (t ^ (t >> 15)) * (t | 1u);
        t ^= t + (t ^ (t >> 7)) * (t | 61u);
        return static_cast<float>((t ^ (t >> 14))) / 4294967296.0f;
    }

    void SpawnVox(Vector3 p, Vector3 v, Vector3 sc, int cIdx, float life, bool lit, float grav, float drag)
    {
        SkillVoxel& sv = voxels_[cursor_];
        cursor_ = (cursor_ + 1) % voxels_.size();
        sv.alive = true;
        sv.lit = lit;
        sv.motionMode = 0;
        sv.colorIdx = cIdx;
        sv.pos = p;
        sv.vel = v;
        sv.scale = sc;
        sv.age = 0.0f;
        sv.life = life;
        sv.gravity = grav;
        sv.drag = drag;
        sv.yStart = p.y;
        sv.yPeak = p.y;
        sv.rot = { Rand01() * 6.28f, Rand01() * 6.28f, Rand01() * 6.28f };
        sv.avel = { (Rand01() - 0.5f) * 12.0f, (Rand01() - 0.5f) * 12.0f, (Rand01() - 0.5f) * 12.0f };
    }

    void SpawnSpearPart(Vector3 p, float yStart, float yPeak, Vector3 sc, Vector3 rot, int cIdx, float life)
    {
        SkillVoxel& sv = voxels_[cursor_];
        cursor_ = (cursor_ + 1) % voxels_.size();
        sv.alive = true;
        sv.lit = false;
        sv.motionMode = 1;
        sv.colorIdx = cIdx;
        sv.pos = p;
        sv.vel = { 0.0f, 0.0f, 0.0f };
        sv.scale = sc;
        sv.age = 0.0f;
        sv.life = life;
        sv.gravity = 0.0f;
        sv.drag = 0.0f;
        sv.yStart = yStart;
        sv.yPeak = yPeak;
        sv.rot = rot;
        sv.avel = { 0.0f, 0.0f, 0.0f };
    }

    void SpawnGroundSeal(Vector3 p, Vector3 sc, Vector3 rot, int cIdx, float life)
    {
        SkillVoxel& sv = voxels_[cursor_];
        cursor_ = (cursor_ + 1) % voxels_.size();
        sv.alive = true;
        sv.lit = false;
        sv.motionMode = 2;
        sv.colorIdx = cIdx;
        sv.pos = p;
        sv.vel = { 0.0f, 0.0f, 0.0f };
        sv.scale = sc;
        sv.age = 0.0f;
        sv.life = life;
        sv.gravity = 0.0f;
        sv.drag = 0.0f;
        sv.yStart = p.y;
        sv.yPeak = p.y;
        sv.rot = rot;
        sv.avel = { 0.0f, 0.0f, 0.0f };
    }

    static Texture2D MakeGlowTex(int size)
    {
        Image img = GenImageColor(size, size, BLANK);
        float half = (size - 1) * 0.5f;
        for (int y = 0; y < size; ++y)
        {
            for (int x = 0; x < size; ++x)
            {
                float dx = (x - half) / half;
                float dy = (y - half) / half;
                float r = std::sqrt(dx * dx + dy * dy);
                float a = 0.0f;
                if (r < 1.0f)
                {
                    float u = 1.0f - r;
                    a = u * u * (0.45f + 0.55f * u);
                }
                Color c{ 255, 255, 255, static_cast<unsigned char>(std::clamp(a, 0.0f, 1.0f) * 255.0f) };
                ImageDrawPixel(&img, x, y, c);
            }
        }
        Texture2D tex = LoadTextureFromImage(img);
        SetTextureFilter(tex, TEXTURE_FILTER_BILINEAR);
        UnloadImage(img);
        return tex;
    }
};
