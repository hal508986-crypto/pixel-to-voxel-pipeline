#pragma once

#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <string>
#include <unordered_map>
#include <unordered_set>

// Render target with BOTH color texture AND sampleable 2D depth texture (for DoF & depth haze).
struct DepthRenderTarget
{
    RenderTexture2D rt{};
    bool loaded = false;

    bool Load(int w, int h)
    {
        Unload();
        rt.id = rlLoadFramebuffer();
        if (rt.id == 0) return false;
        rlEnableFramebuffer(rt.id);

        rt.texture.id = rlLoadTexture(nullptr, w, h, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, 1);
        rt.texture.width = w;
        rt.texture.height = h;
        rt.texture.format = PIXELFORMAT_UNCOMPRESSED_R8G8B8A8;
        rt.texture.mipmaps = 1;
        SetTextureFilter(rt.texture, TEXTURE_FILTER_BILINEAR);
        SetTextureWrap(rt.texture, TEXTURE_WRAP_CLAMP);

        // useRenderBuffer = false -> real sampleable GL_DEPTH_COMPONENT 2D texture!
        rt.depth.id = rlLoadTextureDepth(w, h, false);
        rt.depth.width = w;
        rt.depth.height = h;
        rt.depth.format = 19;
        rt.depth.mipmaps = 1;

        rlFramebufferAttach(rt.id, rt.texture.id, RL_ATTACHMENT_COLOR_CHANNEL0, RL_ATTACHMENT_TEXTURE2D, 0);
        rlFramebufferAttach(rt.id, rt.depth.id, RL_ATTACHMENT_DEPTH, RL_ATTACHMENT_TEXTURE2D, 0);
        bool ok = rlFramebufferComplete(rt.id);
        rlDisableFramebuffer();

        if (!ok)
        {
            Unload();
            return false;
        }
        loaded = true;
        return true;
    }

    void Unload()
    {
        if (rt.id > 0)
        {
            if (rt.texture.id > 0) rlUnloadTexture(rt.texture.id);
            if (rt.depth.id > 0) rlUnloadTexture(rt.depth.id);
            rlUnloadFramebuffer(rt.id);
            rt = RenderTexture2D{};
        }
        loaded = false;
    }
};

// Real-time tracking orthographic shadow map FBO (2048x2048 depth texture, zero color bandwidth).
struct ShadowMapTarget
{
    DepthRenderTarget target;
    int size = 2048;
    Matrix lightVP = MatrixIdentity();

    bool Load(int mapSize = 2048)
    {
        size = mapSize;
        return target.Load(size, size);
    }

    unsigned int DepthTexId() const { return target.rt.depth.id; }

    // Builds a texel-snapped orthographic sun camera centered on focusCenter (prevents shadow swimming!).
    Camera3D BuildLightCamera(Vector3 focusCenter, Vector3 lightDirUnit, float frustumSpan) const
    {
        Vector3 ldir = Vector3Normalize(lightDirUnit);
        Vector3 up = (std::fabs(ldir.y) > 0.98f) ? Vector3{ 0.0f, 0.0f, 1.0f } : Vector3{ 0.0f, 1.0f, 0.0f };
        Vector3 right = Vector3Normalize(Vector3CrossProduct(up, ldir));
        Vector3 camUp = Vector3CrossProduct(ldir, right);

        // Snap focusCenter to shadow map texel grid in light space
        float texelWorld = frustumSpan / static_cast<float>(std::max(1, size));
        float rx = std::floor(Vector3DotProduct(focusCenter, right) / texelWorld + 0.5f) * texelWorld;
        float ry = std::floor(Vector3DotProduct(focusCenter, camUp) / texelWorld + 0.5f) * texelWorld;
        float rz = Vector3DotProduct(focusCenter, ldir);
        Vector3 snapped = Vector3Add(
            Vector3Add(Vector3Scale(right, rx), Vector3Scale(camUp, ry)),
            Vector3Scale(ldir, rz));

        Camera3D lcam{};
        lcam.target = snapped;
        lcam.position = Vector3Add(snapped, Vector3Scale(ldir, 42.0f));
        lcam.up = camUp;
        lcam.fovy = frustumSpan;
        lcam.projection = CAMERA_ORTHOGRAPHIC;
        return lcam;
    }

    void Unload()
    {
        target.Unload();
    }
};

// Computes linear orthographic focus depth in [0, 1] matching rlgl's [RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR].
static inline float ComputeOrthoFocusDepth(const Camera3D& cam, Vector3 focusWorldPos)
{
    Vector3 fwd = Vector3Normalize(Vector3Subtract(cam.target, cam.position));
    float dist = Vector3DotProduct(Vector3Subtract(focusWorldPos, cam.position), fwd);
    const float zNear = static_cast<float>(RL_CULL_DISTANCE_NEAR);
    const float zFar = static_cast<float>(RL_CULL_DISTANCE_FAR);
    return std::clamp((dist - zNear) / (zFar - zNear), 0.0f, 1.0f);
}

// Computes linear view-space distance (meters) from camera plane to focusWorldPos (works for BOTH Ortho & Perspective!).
static inline float ComputeFocusDistanceMeters(const Camera3D& cam, Vector3 focusWorldPos)
{
    Vector3 fwd = Vector3Normalize(Vector3Subtract(cam.target, cam.position));
    return std::max(0.25f, Vector3DotProduct(Vector3Subtract(focusWorldPos, cam.position), fwd));
}

// Lightweight automatic grid collision & height map built directly from any .scene file!
// Lets playable voxel characters run smoothly across floors, bridges, stairs, and rooms while
// colliding cleanly against tall dead-end blockers, props, chests, cliffs, water, and abyss drops.
struct SceneWalkGrid
{
    std::unordered_map<int64_t, float> cellY;
    std::unordered_set<int64_t> blocked;
    std::unordered_set<int64_t> stairs;

    static int64_t Key(int gx, int gz)
    {
        return (static_cast<int64_t>(gx) << 32) ^ static_cast<uint32_t>(gz);
    }

    static std::string Lower(const std::string& s)
    {
        std::string r = s;
        std::transform(r.begin(), r.end(), r.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        return r;
    }

    void RegisterInstance(const std::string& path, float x, float y, float z, bool isRigged)
    {
        std::string lp = Lower(path);
        int gx = static_cast<int>(std::round(x));
        int gz = static_cast<int>(std::round(z));
        int64_t k = Key(gx, gz);

        if (isRigged)
        {
            // Interactive chests block walking through them; characters do not lock cells permanently
            if (lp.find("chest") != std::string::npos) blocked.insert(k);
            return;
        }

        // Open archways are walkable underneath!
        if (lp.find("arch") != std::string::npos) return;

        bool isObstacle =
            lp.find("blocker") != std::string::npos ||
            lp.find("tree") != std::string::npos ||
            lp.find("pine") != std::string::npos ||
            lp.find("larch") != std::string::npos ||
            lp.find("oak") != std::string::npos ||
            lp.find("crag") != std::string::npos ||
            lp.find("boulder") != std::string::npos ||
            lp.find("pillar") != std::string::npos ||
            lp.find("watchtower") != std::string::npos ||
            lp.find("cairn") != std::string::npos ||
            lp.find("rail") != std::string::npos ||
            lp.find("brazier") != std::string::npos ||
            lp.find("torch") != std::string::npos ||
            lp.find("crystal") != std::string::npos ||
            lp.find("mushroom") != std::string::npos ||
            lp.find("supply") != std::string::npos ||
            lp.find("crate") != std::string::npos ||
            lp.find("barrel") != std::string::npos ||
            lp.find("signpost") != std::string::npos ||
            lp.find("campfire") != std::string::npos ||
            lp.find("statue") != std::string::npos;

        if (isObstacle)
        {
            blocked.insert(k);
            return;
        }

        // Non-walkable terrain skirts, water, lava
        if (lp.find("skirt") != std::string::npos ||
            lp.find("cliff") != std::string::npos ||
            lp.find("water") != std::string::npos ||
            lp.find("lava") != std::string::npos)
        {
            return;
        }

        // Walkable floor / bridge / stairs / trail / grass / snow / rock tile
        bool isStair = (lp.find("stair") != std::string::npos);
        auto it = cellY.find(k);
        if (it == cellY.end() || y > it->second)
        {
            cellY[k] = y;
        }
        if (isStair) stairs.insert(k);
    }

    bool SampleGround(float wx, float wz, float curY, float& outY) const
    {
        int gx = static_cast<int>(std::round(wx));
        int gz = static_cast<int>(std::round(wz));
        int64_t k = Key(gx, gz);
        if (blocked.count(k)) return false;
        auto it = cellY.find(k);
        if (it == cellY.end()) return false;
        float gy = it->second;
        if (std::fabs(gy - curY) > 0.62f) return false;
        outY = gy;
        return true;
    }

    bool CanStand(float wx, float wz, float curY, float& outY) const
    {
        float centerY = curY;
        if (!SampleGround(wx, wz, curY, centerY)) return false;
        // Soft body radius check (0.24m) so characters don't clip into blockers or hang off cliffs
        const float r = 0.24f;
        const float ox[4] = { r, -r, 0.0f, 0.0f };
        const float oz[4] = { 0.0f, 0.0f, r, -r };
        for (int i = 0; i < 4; ++i)
        {
            float tmpY = centerY;
            if (!SampleGround(wx + ox[i], wz + oz[i], centerY, tmpY)) return false;
        }
        outY = centerY;
        return true;
    }

    bool TryMove(float& x, float& z, float& y, float dx, float dz, float dt) const
    {
        float targetY = y;
        bool moved = false;
        if (CanStand(x + dx, z + dz, y, targetY))
        {
            x += dx; z += dz; moved = true;
        }
        else if (std::fabs(dx) > 1e-5f && CanStand(x + dx, z, y, targetY))
        {
            x += dx; moved = true;
        }
        else if (std::fabs(dz) > 1e-5f && CanStand(x, z + dz, y, targetY))
        {
            z += dz; moved = true;
        }
        if (moved)
        {
            // Smooth height interpolation when stepping up/down stairs
            float blend = std::min(1.0f, dt * 14.0f);
            y = y + (targetY - y) * blend;
            if (std::fabs(targetY - y) < 0.005f) y = targetY;
        }
        return moved;
    }
};
