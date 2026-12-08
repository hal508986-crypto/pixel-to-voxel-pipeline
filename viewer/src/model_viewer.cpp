// Standalone Portable Voxel Model & VFX Viewer (C++17 + raylib 5.5)
// Zero external shader files required: deploys as 2 files (voxel_model_viewer.exe + raylib.dll).
// Supports:
//   - Skinned voxel GLB models (smooth 17ms-bake interpolation, emissiveTexture, extras.loop)
//   - True glTF 2.0 Node-TRS animated VFX GLBs (solo or time-synced overlay on any model)
//   - Built-in GPU instanced Breath VFX presets (Fire / Ice / Poison / Dark + 2 dynamic point lights)
//   - Drag & drop (.glb / multiple .glb / folder) + Windows Unicode Open File dialog + folder switcher
//   - Cel shading, 2px 3D screen-space ink outline, 1m SRPG grid, 1.41m humanoid reference gauge, QA metrics

#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"

#include "glb_vfx_player.h"
#include "voxel_vfx.h"
#include "win_file_dialog.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <iostream>
#include <string>
#include <vector>

namespace fs = std::filesystem;

namespace
{

// -----------------------------------------------------------------------------
// Embedded GLSL 330 Shaders (zero external shader files needed!)
// -----------------------------------------------------------------------------
const char* kLitVs = R"GLSL(
#version 330
#define MAX_BONE_NUM 64
in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;
in vec4 vertexColor;
in vec4 vertexBoneIds;
in vec4 vertexBoneWeights;

uniform mat4 mvp;
uniform mat4 matModel;
uniform int useSkinning;
uniform mat4 boneMatrices[MAX_BONE_NUM];

out vec2 fragTexCoord;
out vec4 fragColor;
out vec3 fragNormal;
out vec3 fragPosition;

void main()
{
    vec4 localPos = vec4(vertexPosition, 1.0);
    vec3 localNormal = vertexNormal;
    if (useSkinning != 0)
    {
        int b0 = clamp(int(vertexBoneIds.x + 0.5), 0, MAX_BONE_NUM - 1);
        int b1 = clamp(int(vertexBoneIds.y + 0.5), 0, MAX_BONE_NUM - 1);
        int b2 = clamp(int(vertexBoneIds.z + 0.5), 0, MAX_BONE_NUM - 1);
        int b3 = clamp(int(vertexBoneIds.w + 0.5), 0, MAX_BONE_NUM - 1);
        mat4 skinMat =
            boneMatrices[b0] * vertexBoneWeights.x +
            boneMatrices[b1] * vertexBoneWeights.y +
            boneMatrices[b2] * vertexBoneWeights.z +
            boneMatrices[b3] * vertexBoneWeights.w;
        float wSum = vertexBoneWeights.x + vertexBoneWeights.y + vertexBoneWeights.z + vertexBoneWeights.w;
        if (wSum > 0.0001)
        {
            localPos = skinMat * localPos;
            localNormal = mat3(skinMat) * localNormal;
        }
    }
    vec4 worldPos = matModel * localPos;
    fragPosition = worldPos.xyz;
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
    fragNormal = normalize(mat3(matModel) * localNormal);
    gl_Position = mvp * localPos;
}
)GLSL";

const char* kInstVs = R"GLSL(
#version 330
#define MAX_BONE_NUM 64
in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;
in vec4 vertexColor;
in vec4 vertexBoneIds;
in vec4 vertexBoneWeights;
layout(location = 10) in mat4 instanceTransform;

uniform mat4 mvp;
uniform int useSkinning;
uniform mat4 boneMatrices[MAX_BONE_NUM];

out vec2 fragTexCoord;
out vec4 fragColor;
out vec3 fragNormal;
out vec3 fragPosition;

void main()
{
    vec4 localPos = vec4(vertexPosition, 1.0);
    vec3 localNormal = vertexNormal;
    vec4 worldPos = instanceTransform * localPos;
    fragPosition = worldPos.xyz;
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
    fragNormal = normalize(mat3(instanceTransform) * localNormal);
    gl_Position = mvp * worldPos;
}
)GLSL";

const char* kLitFs = R"GLSL(
#version 330
in vec2 fragTexCoord;
in vec4 fragColor;
in vec3 fragNormal;
in vec3 fragPosition;

uniform sampler2D texture0;
uniform sampler2D emissiveTex;
uniform vec4 colDiffuse;
uniform int enableLighting;
uniform int celShading;
uniform int hasEmissiveTex;
uniform vec3 emissiveFactor;
uniform vec3 lightDir;
uniform vec3 pointLightPos0;
uniform vec3 pointLightColor0;
uniform float pointLightPower0;
uniform vec3 pointLightPos1;
uniform vec3 pointLightColor1;
uniform float pointLightPower1;

out vec4 finalColor;

vec3 evalPointLight(vec3 p, vec3 n, vec3 lp, vec3 lc, float power)
{
    if (power <= 0.001) return vec3(0.0);
    vec3 toL = lp - p;
    float d = length(toL);
    vec3 ldir = toL / max(d, 0.001);
    float ndl = clamp(dot(n, ldir) * 0.72 + 0.28, 0.0, 1.0);
    float att = power / (1.0 + 0.55 * d + 0.42 * d * d);
    return lc * (ndl * att);
}

void main()
{
    vec4 texel = texture(texture0, fragTexCoord);
    vec4 base = texel * colDiffuse * fragColor;
    if (base.a < 0.05) discard;

    vec3 emis = vec3(0.0);
    if (hasEmissiveTex != 0)
    {
        emis = texture(emissiveTex, fragTexCoord).rgb * emissiveFactor;
    }
    else if (dot(emissiveFactor, emissiveFactor) > 0.0001)
    {
        emis = emissiveFactor;
    }

    if (enableLighting == 0)
    {
        finalColor = vec4(clamp(base.rgb + emis * 0.65, 0.0, 1.0), base.a);
        return;
    }

    vec3 n = normalize(fragNormal);
    float ndotl = dot(n, lightDir);
    vec3 ptLight = vec3(0.0);
    if (pointLightPower0 > 0.001) ptLight += evalPointLight(fragPosition, n, pointLightPos0, pointLightColor0, pointLightPower0);
    if (pointLightPower1 > 0.001) ptLight += evalPointLight(fragPosition, n, pointLightPos1, pointLightColor1, pointLightPower1);

    if (celShading != 0)
    {
        vec3 shade;
        if (ndotl > 0.38 || n.y > 0.7)      shade = vec3(1.03, 1.02, 1.00);
        else if (ndotl > -0.05)             shade = vec3(0.91, 0.90, 0.94);
        else                                shade = vec3(0.74, 0.72, 0.80);
        vec3 litCol = max(base.rgb * (shade + ptLight), emis * 1.05);
        finalColor = vec4(clamp(litCol, 0.0, 1.0), base.a);
        return;
    }

    float diff = max(ndotl, 0.0);
    float hemi = 0.5 * n.y + 0.5;
    vec3 ambient = mix(vec3(0.46, 0.48, 0.56), vec3(0.66, 0.68, 0.72), hemi);
    vec3 keyLight = vec3(0.56, 0.54, 0.50) * diff;
    vec3 fillDir = normalize(vec3(-0.6, 0.35, -0.7));
    vec3 fillLight = vec3(0.14, 0.16, 0.22) * max(dot(n, fillDir), 0.0);
    vec3 lit = max(base.rgb * clamp(ambient + keyLight + fillLight + ptLight, vec3(0.0), vec3(1.45)), emis * 1.05);
    finalColor = vec4(clamp(lit, 0.0, 1.0), base.a);
}
)GLSL";

const char* kOutlineFs = R"GLSL(
#version 330
in vec2 fragTexCoord;
in vec4 fragColor;

uniform sampler2D texture0;
uniform vec2 texelSize;
uniform float outlineRadius;
uniform vec4 outlineColor;

out vec4 finalColor;

void main()
{
    vec4 center = texture(texture0, fragTexCoord);
    if (center.a > 0.5)
    {
        finalColor = center;
        return;
    }
    if (outlineRadius <= 0.01) discard;
    int r = int(clamp(round(outlineRadius), 1.0, 3.0));
    for (int dy = -r; dy <= r; ++dy)
    {
        for (int dx = -r; dx <= r; ++dx)
        {
            if (dx == 0 && dy == 0) continue;
            if (r >= 2 && (abs(dx) + abs(dy) > r + 1)) continue;
            if (texture(texture0, fragTexCoord + vec2(float(dx), float(dy)) * texelSize).a > 0.5)
            {
                finalColor = outlineColor;
                return;
            }
        }
    }
    discard;
}
)GLSL";

// -----------------------------------------------------------------------------
// Shader uniform bundle
// -----------------------------------------------------------------------------
struct LitShaderBundle
{
    Shader shader{};
    int useSkinLoc = -1;
    int enableLitLoc = -1;
    int celLoc = -1;
    int hasEmisLoc = -1;
    int emisFacLoc = -1;
    int lightDirLoc = -1;
    int ptPos0Loc = -1, ptCol0Loc = -1, ptPow0Loc = -1;
    int ptPos1Loc = -1, ptCol1Loc = -1, ptPow1Loc = -1;

    void Load(const char* vs, const char* fs)
    {
        shader = LoadShaderFromMemory(vs, fs);
        shader.locs[SHADER_LOC_MAP_EMISSION] = GetShaderLocation(shader, "emissiveTex");
        useSkinLoc = GetShaderLocation(shader, "useSkinning");
        enableLitLoc = GetShaderLocation(shader, "enableLighting");
        celLoc = GetShaderLocation(shader, "celShading");
        hasEmisLoc = GetShaderLocation(shader, "hasEmissiveTex");
        emisFacLoc = GetShaderLocation(shader, "emissiveFactor");
        lightDirLoc = GetShaderLocation(shader, "lightDir");
        ptPos0Loc = GetShaderLocation(shader, "pointLightPos0");
        ptCol0Loc = GetShaderLocation(shader, "pointLightColor0");
        ptPow0Loc = GetShaderLocation(shader, "pointLightPower0");
        ptPos1Loc = GetShaderLocation(shader, "pointLightPos1");
        ptCol1Loc = GetShaderLocation(shader, "pointLightColor1");
        ptPow1Loc = GetShaderLocation(shader, "pointLightPower1");
    }

    void SetLighting(Vector3 lightDir, bool enableLit, bool cel,
        Vector3 p0, Vector3 c0, float pw0,
        Vector3 p1, Vector3 c1, float pw1)
    {
        int el = enableLit ? 1 : 0;
        int cs = cel ? 1 : 0;
        if (lightDirLoc >= 0) SetShaderValue(shader, lightDirLoc, &lightDir, SHADER_UNIFORM_VEC3);
        if (enableLitLoc >= 0) SetShaderValue(shader, enableLitLoc, &el, SHADER_UNIFORM_INT);
        if (celLoc >= 0) SetShaderValue(shader, celLoc, &cs, SHADER_UNIFORM_INT);
        if (ptPos0Loc >= 0) SetShaderValue(shader, ptPos0Loc, &p0, SHADER_UNIFORM_VEC3);
        if (ptCol0Loc >= 0) SetShaderValue(shader, ptCol0Loc, &c0, SHADER_UNIFORM_VEC3);
        if (ptPow0Loc >= 0) SetShaderValue(shader, ptPow0Loc, &pw0, SHADER_UNIFORM_FLOAT);
        if (ptPos1Loc >= 0) SetShaderValue(shader, ptPos1Loc, &p1, SHADER_UNIFORM_VEC3);
        if (ptCol1Loc >= 0) SetShaderValue(shader, ptCol1Loc, &c1, SHADER_UNIFORM_VEC3);
        if (ptPow1Loc >= 0) SetShaderValue(shader, ptPow1Loc, &pw1, SHADER_UNIFORM_FLOAT);
    }

    void Unload() { if (shader.id > 0) UnloadShader(shader); }
};

// -----------------------------------------------------------------------------
// Smooth raylib skinned animation interpolation (17ms bake grid -> continuous t)
// -----------------------------------------------------------------------------
static constexpr float kRaylibBakeDt = 0.017f;

static void PoseModelSmooth(Model& model, const ModelAnimation& anim, float timeSec, std::vector<Transform>& scratchPose)
{
    if (anim.frameCount <= 0 || anim.boneCount <= 0 || anim.framePoses == nullptr) return;
    float fCont = (timeSec <= 0.0f) ? 0.0f : (timeSec / kRaylibBakeDt);
    int lastF = anim.frameCount - 1;
    int f0 = std::clamp(static_cast<int>(std::floor(fCont)), 0, lastF);
    int f1 = std::min(f0 + 1, lastF);
    float alpha = std::clamp(fCont - static_cast<float>(f0), 0.0f, 1.0f);

    if (f0 == f1 || alpha < 1e-4f)
    {
        UpdateModelAnimation(model, anim, f0);
        return;
    }
    scratchPose.resize(static_cast<size_t>(anim.boneCount));
    for (int b = 0; b < anim.boneCount; ++b)
    {
        const Transform& a = anim.framePoses[f0][b];
        const Transform& c = anim.framePoses[f1][b];
        Quaternion q1 = c.rotation;
        if (a.rotation.x * q1.x + a.rotation.y * q1.y + a.rotation.z * q1.z + a.rotation.w * q1.w < 0.0f)
        {
            q1.x = -q1.x; q1.y = -q1.y; q1.z = -q1.z; q1.w = -q1.w;
        }
        scratchPose[b].translation = Vector3Lerp(a.translation, c.translation, alpha);
        scratchPose[b].rotation = QuaternionNormalize(QuaternionSlerp(a.rotation, q1, alpha));
        scratchPose[b].scale = Vector3Lerp(a.scale, c.scale, alpha);
    }
    Transform* oneFrame[1] = { scratchPose.data() };
    ModelAnimation tmp = anim;
    tmp.frameCount = 1;
    tmp.framePoses = oneFrame;
    UpdateModelAnimation(model, tmp, 0);
}

// -----------------------------------------------------------------------------
// Helper utilities
// -----------------------------------------------------------------------------
static std::string ToLowerStr(std::string s)
{
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

static bool IsLikelyVfxPath(const fs::path& p)
{
    std::string fname = ToLowerStr(p.filename().u8string());
    std::string parent = ToLowerStr(p.parent_path().filename().u8string());
    return (fname.rfind("vfx_", 0) == 0 || fname.find("_vfx") != std::string::npos || parent == "vfx");
}

static bool IsGlbPath(const fs::path& p)
{
    return ToLowerStr(p.extension().u8string()) == ".glb";
}

static std::string FormatBytes(size_t b)
{
    char buf[64];
    if (b >= 1024u * 1024u) std::snprintf(buf, sizeof(buf), "%.2f MB", b / (1024.0 * 1024.0));
    else if (b >= 1024u) std::snprintf(buf, sizeof(buf), "%.1f KB", b / 1024.0);
    else std::snprintf(buf, sizeof(buf), "%zu B", b);
    return buf;
}

static std::string TruncateLabel(const std::string& s, size_t maxChars)
{
    if (s.size() <= maxChars) return s;
    if (maxChars <= 3) return s.substr(0, maxChars);
    return s.substr(0, maxChars - 3) + "...";
}

// -----------------------------------------------------------------------------
// Studio floor & 1.41m humanoid reference gauge
// -----------------------------------------------------------------------------
static void DrawStudioFloor(bool darkBg, bool showGrid, bool showRefBar, float span)
{
    if (!showGrid) return;
    int half = std::clamp(static_cast<int>(std::ceil(span * 1.4f)), 4, 14);
    Color cEven = darkBg ? Color{ 44, 50, 66, 255 } : Color{ 208, 214, 224, 255 };
    Color cOdd  = darkBg ? Color{ 36, 41, 55, 255 } : Color{ 192, 199, 212, 255 };
    Color cLine = darkBg ? Color{ 68, 78, 102, 255 } : Color{ 150, 160, 178, 255 };

    for (int z = -half; z < half; ++z)
    {
        for (int x = -half; x < half; ++x)
        {
            Color tile = (((x + z) & 1) == 0) ? cEven : cOdd;
            DrawPlane({ x + 0.5f, -0.002f, z + 0.5f }, { 1.0f, 1.0f }, tile);
        }
    }
    for (int i = -half; i <= half; ++i)
    {
        DrawLine3D({ (float)i, 0.001f, (float)-half }, { (float)i, 0.001f, (float)half }, cLine);
        DrawLine3D({ (float)-half, 0.001f, (float)i }, { (float)half, 0.001f, (float)i }, cLine);
    }
    // Origin XYZ axes
    DrawLine3D({ 0.0f, 0.003f, 0.0f }, { 0.65f, 0.003f, 0.0f }, Color{ 230, 75, 75, 255 });
    DrawLine3D({ 0.0f, 0.003f, 0.0f }, { 0.0f, 0.65f, 0.0f }, Color{ 85, 220, 105, 255 });
    DrawLine3D({ 0.0f, 0.003f, 0.0f }, { 0.0f, 0.003f, 0.65f }, Color{ 80, 150, 245, 255 });

    // 1.41m (3-head humanoid standard) height gauge on the side
    if (showRefBar)
    {
        float gx = -std::max(1.1f, span * 0.7f);
        Color gCol = darkBg ? Color{ 110, 220, 190, 200 } : Color{ 35, 130, 115, 220 };
        DrawLine3D({ gx, 0.0f, 0.0f }, { gx, 1.414f, 0.0f }, gCol);
        DrawLine3D({ gx - 0.10f, 1.414f, 0.0f }, { gx + 0.10f, 1.414f, 0.0f }, gCol);
        DrawLine3D({ gx - 0.06f, 1.000f, 0.0f }, { gx + 0.06f, 1.000f, 0.0f }, Color{ 180, 180, 190, 170 });
        DrawLine3D({ gx - 0.06f, 0.002f, 0.0f }, { gx + 0.06f, 0.002f, 0.0f }, gCol);
    }
}

// -----------------------------------------------------------------------------
// Viewer state
// -----------------------------------------------------------------------------
struct FolderEntry
{
    fs::path path;
    std::string label;
    bool isVfx = false;
};

struct ViewerApp
{
    // Main asset (either skinned raylib Model OR Node-TRS GlbNodeVfx)
    fs::path mainPath;
    bool mainLoaded = false;
    bool mainIsNodeVfx = false;
    glb_vfx::GlbMeta mainMeta;
    Model skinnedModel{};
    ModelAnimation* skinnedAnims = nullptr;
    int skinnedAnimCount = 0;
    std::vector<Transform> poseScratch;
    glb_vfx::GlbNodeVfx mainNodeAsset;
    BoundingBox mainBounds{ { -0.5f, 0.0f, -0.5f }, { 0.5f, 1.4f, 0.5f } };

    // Overlay VFX GLB (true Node-TRS animated GLB overlaid on main asset!)
    fs::path vfxPath;
    bool vfxOverlayOn = false;
    glb_vfx::GlbMeta vfxMeta;
    glb_vfx::GlbNodeVfx vfxAsset;
    int vfxClipIdx = 0;
    float vfxTriggerFrac = 0.25f;
    float vfxOffsetY = 0.0f;
    float vfxOffsetZ = 0.0f;
    float vfxClock = 0.0f;

    // Built-in GPU Voxel Breath VFX
    BreathVfxSystem gpuVfx;
    int gpuVfxMode = -1; // -1=OFF, 0=Fire, 1=Ice, 2=Poison, 3=Dark
    float gpuVfxTime = 0.0f;

    // Playback
    int clipIdx = 0;
    float animTime = 0.0f;
    bool playing = true;
    bool loopOverride = true;
    float speed = 1.0f;

    // Camera
    float camYawDeg = 35.0f;
    float camPitchDeg = 20.0f;
    float camDist = 3.2f;
    Vector3 camTarget{ 0.0f, 0.7f, 0.0f };
    bool ortho = true;
    bool autoOrbit = false;

    // Display toggles
    bool celShading = true;
    bool inkOutline = true;
    bool showGrid = true;
    bool showRefBar = true;
    bool wireOverlay = false;
    int bgMode = 0; // 0=Dark studio, 1=Slate, 2=Light studio
    bool showHud = true;

    // Folder browser
    std::vector<FolderEntry> folderModels;
    std::vector<FolderEntry> folderVfx;
    int modelScroll = 0;
    int vfxScroll = 0;
    std::string statusBanner;
    float statusTimer = 0.0f;

    // Shaders & offscreen outline RT
    LitShaderBundle lit;
    LitShaderBundle instLit;
    Shader outlineShader{};
    int outlineTexelLoc = -1;
    int outlineRadiusLoc = -1;
    int outlineColorLoc = -1;
    RenderTexture2D offscreen{};
    int rtW = 0, rtH = 0;

    void SetStatus(const std::string& msg, float sec = 3.5f)
    {
        statusBanner = msg;
        statusTimer = sec;
    }

    void EnsureOffscreen(int w, int h)
    {
        if (w <= 0 || h <= 0) return;
        if (offscreen.id > 0 && rtW == w && rtH == h) return;
        if (offscreen.id > 0) UnloadRenderTexture(offscreen);
        offscreen = LoadRenderTexture(w, h);
        SetTextureFilter(offscreen.texture, TEXTURE_FILTER_POINT);
        SetTextureWrap(offscreen.texture, TEXTURE_WRAP_CLAMP);
        rtW = w; rtH = h;
    }

    void UnloadMain()
    {
        if (skinnedAnims != nullptr)
        {
            UnloadModelAnimations(skinnedAnims, skinnedAnimCount);
            skinnedAnims = nullptr;
            skinnedAnimCount = 0;
        }
        if (mainLoaded && !mainIsNodeVfx)
        {
            // Detach borrowed emissive textures & shared shader before UnloadModel
            for (int i = 0; i < skinnedModel.materialCount; ++i)
            {
                skinnedModel.materials[i].shader.id = rlGetShaderIdDefault();
                skinnedModel.materials[i].maps[MATERIAL_MAP_EMISSION].texture = { rlGetTextureIdDefault(), 1, 1, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8 };
            }
            UnloadModel(skinnedModel);
            skinnedModel = {};
        }
        mainNodeAsset.Unload();
        mainMeta.Unload();
        mainLoaded = false;
        mainIsNodeVfx = false;
    }

    void UnloadVfxOverlay()
    {
        vfxAsset.Unload();
        vfxMeta.Unload();
        vfxOverlayOn = false;
        vfxPath.clear();
    }

    void ReframeCamera()
    {
        Vector3 sz = Vector3Subtract(mainBounds.max, mainBounds.min);
        float maxDim = std::max({ sz.x, sz.y, sz.z, 0.5f });
        camTarget = {
            0.5f * (mainBounds.min.x + mainBounds.max.x),
            0.5f * (mainBounds.min.y + mainBounds.max.y),
            0.5f * (mainBounds.min.z + mainBounds.max.z)
        };
        camDist = std::clamp(maxDim * 2.15f, 1.4f, 18.0f);
    }

    void ScanFolderForAssets(const fs::path& baseDir)
    {
        folderModels.clear();
        folderVfx.clear();
        modelScroll = 0;
        vfxScroll = 0;
        if (baseDir.empty() || !fs::exists(baseDir)) return;

        // Collect candidate roots: baseDir, parent if baseDir is "glb" or "vfx"
        fs::path scanRoot = baseDir;
        std::string leaf = ToLowerStr(baseDir.filename().u8string());
        if ((leaf == "glb" || leaf == "vfx") && baseDir.has_parent_path())
            scanRoot = baseDir.parent_path();

        std::vector<fs::path> found;
        std::error_code ec;
        auto walk = [&](auto& self, const fs::path& d, int depthLeft) -> void {
            if (!fs::is_directory(d, ec)) return;
            for (const auto& entry : fs::directory_iterator(d, ec))
            {
                if (ec) break;
                if (entry.is_regular_file(ec) && IsGlbPath(entry.path()))
                {
                    found.push_back(entry.path());
                }
                else if (depthLeft > 0 && entry.is_directory(ec))
                {
                    std::string dn = ToLowerStr(entry.path().filename().u8string());
                    if (dn.rfind("_", 0) == 0 || dn == ".git" || dn == "build") continue;
                    self(self, entry.path(), depthLeft - 1);
                }
                if (found.size() >= 240) break;
            }
        };
        walk(walk, scanRoot, 3);
        std::sort(found.begin(), found.end());
        found.erase(std::unique(found.begin(), found.end()), found.end());

        for (const auto& p : found)
        {
            FolderEntry fe;
            fe.path = p;
            std::string relParent = p.parent_path().filename().u8string();
            std::string rootName = scanRoot.filename().u8string();
            if (!relParent.empty() && relParent != rootName && ToLowerStr(relParent) != "glb" && ToLowerStr(relParent) != "vfx" && ToLowerStr(relParent) != "models")
                fe.label = relParent + "/" + p.filename().u8string();
            else
                fe.label = p.filename().u8string();
            fe.isVfx = IsLikelyVfxPath(p);
            if (fe.isVfx) folderVfx.push_back(std::move(fe));
            else folderModels.push_back(std::move(fe));
        }
    }

    bool LoadVfxOverlay(const fs::path& path)
    {
        glb_vfx::GlbRaw raw;
        if (!raw.Load(path))
        {
            SetStatus("Failed to parse VFX GLB: " + path.filename().u8string());
            return false;
        }
        UnloadVfxOverlay();
        vfxMeta.LoadFrom(raw);
        if (!vfxAsset.LoadFrom(raw))
        {
            SetStatus("Failed to load VFX meshes: " + path.filename().u8string());
            return false;
        }
        vfxPath = path;
        vfxClipIdx = 0;
        vfxClock = 0.0f;
        vfxOverlayOn = true;
        SetStatus("VFX Overlay ON: " + path.filename().u8string());
        return true;
    }

    bool LoadMainAsset(const fs::path& path, bool rescanFolder = true)
    {
        glb_vfx::GlbRaw raw;
        if (!raw.Load(path))
        {
            SetStatus("Invalid GLB: " + path.filename().u8string());
            return false;
        }
        UnloadMain();
        mainMeta.LoadFrom(raw);
        mainPath = path;
        clipIdx = 0;
        animTime = 0.0f;
        playing = true;

        if (mainMeta.hasSkins)
        {
            std::string rlPath = WidePathToRaylibPath(path.wstring());
            skinnedModel = LoadModel(rlPath.c_str());
            if (skinnedModel.meshCount <= 0)
            {
                SetStatus("raylib failed to load: " + path.filename().u8string());
                UnloadMain();
                return false;
            }
            for (int i = 0; i < skinnedModel.materialCount; ++i)
            {
                skinnedModel.materials[i].shader = lit.shader;
                Texture2D& t = skinnedModel.materials[i].maps[MATERIAL_MAP_DIFFUSE].texture;
                if (t.id > 0)
                {
                    SetTextureFilter(t, TEXTURE_FILTER_POINT);
                    SetTextureWrap(t, TEXTURE_WRAP_CLAMP);
                }
                if (!mainMeta.matEmissive.empty())
                {
                    int mi = std::min(i, static_cast<int>(mainMeta.matEmissive.size()) - 1);
                    // Raylib often leaves material 0 as default and puts glTF mat 0 at index 1
                    if (mainMeta.matEmissive.size() == 1) mi = 0;
                    if (mainMeta.matEmissive[mi].hasEmissiveTex)
                    {
                        skinnedModel.materials[i].maps[MATERIAL_MAP_EMISSION].texture = mainMeta.matEmissive[mi].emissiveTex;
                    }
                }
            }
            skinnedAnims = LoadModelAnimations(rlPath.c_str(), &skinnedAnimCount);
            if (skinnedAnimCount > 0) UpdateModelAnimation(skinnedModel, skinnedAnims[0], 0);
            mainBounds = GetModelBoundingBox(skinnedModel);
            mainIsNodeVfx = false;
            mainLoaded = true;
        }
        else
        {
            // Non-skinned (animated VFX GLB or static voxel prop) -> true Node-TRS player!
            if (!mainNodeAsset.LoadFrom(raw))
            {
                SetStatus("Failed to load meshes: " + path.filename().u8string());
                UnloadMain();
                return false;
            }
            mainBounds = mainNodeAsset.ComputeAnimatedBounds(0);
            mainIsNodeVfx = true;
            mainLoaded = true;
            if (!mainNodeAsset.clips.empty())
                animTime = 0.0f;
        }

        if (!mainMeta.clips.empty())
            loopOverride = mainMeta.clips[0].loop;

        ReframeCamera();
        if (rescanFolder) ScanFolderForAssets(path.parent_path());

        // Auto-reset GPU VFX when switching models
        gpuVfx.Reset();
        gpuVfxTime = 0.0f;

        SetStatus("Loaded: " + path.filename().u8string() +
            (mainIsNodeVfx ? " [Node-TRS / Static]" : " [Skinned]"));
        return true;
    }

    float CurrentClipDuration() const
    {
        if (mainIsNodeVfx)
        {
            if (clipIdx >= 0 && clipIdx < static_cast<int>(mainNodeAsset.clips.size()))
                return mainNodeAsset.clips[clipIdx].duration;
            return 0.0f;
        }
        if (clipIdx >= 0 && clipIdx < static_cast<int>(mainMeta.clips.size()) && mainMeta.clips[clipIdx].duration > 1e-4f)
            return mainMeta.clips[clipIdx].duration;
        if (skinnedAnims && clipIdx >= 0 && clipIdx < skinnedAnimCount && skinnedAnims[clipIdx].frameCount > 1)
            return (skinnedAnims[clipIdx].frameCount - 1) * kRaylibBakeDt;
        return 0.0f;
    }

    int ClipCount() const
    {
        if (mainIsNodeVfx) return static_cast<int>(mainNodeAsset.clips.size());
        return std::max(skinnedAnimCount, static_cast<int>(mainMeta.clips.size()));
    }

    void SelectClip(int idx)
    {
        int cnt = ClipCount();
        if (cnt <= 0) return;
        clipIdx = ((idx % cnt) + cnt) % cnt;
        animTime = 0.0f;
        vfxClock = 0.0f;
        gpuVfx.Reset();
        gpuVfxTime = 0.0f;
        if (clipIdx < static_cast<int>(mainMeta.clips.size()))
            loopOverride = mainMeta.clips[clipIdx].loop;
        else
            loopOverride = true;
    }

    Camera3D BuildCamera() const
    {
        Camera3D cam{};
        float yaw = camYawDeg * DEG2RAD;
        float pitch = camPitchDeg * DEG2RAD;
        float cp = std::cos(pitch);
        cam.position = {
            camTarget.x + camDist * cp * std::sin(yaw),
            camTarget.y + camDist * std::sin(pitch),
            camTarget.z + camDist * cp * std::cos(yaw)
        };
        cam.target = camTarget;
        cam.up = { 0.0f, 1.0f, 0.0f };
        cam.projection = ortho ? CAMERA_ORTHOGRAPHIC : CAMERA_PERSPECTIVE;
        cam.fovy = ortho ? (camDist * 0.72f) : 40.0f;
        return cam;
    }

    void UpdateSim(float dt)
    {
        if (statusTimer > 0.0f) statusTimer = std::max(0.0f, statusTimer - dt);
        if (autoOrbit) camYawDeg = std::fmod(camYawDeg + 22.0f * dt, 360.0f);

        float dur = CurrentClipDuration();
        if (playing && dur > 1e-4f)
        {
            animTime += dt * speed;
            if (animTime > dur)
            {
                if (loopOverride) animTime = std::fmod(animTime, dur);
                else animTime = std::fmod(animTime, dur + 0.35f); // short hold then replay for easy inspection
            }
        }
        float evalT = (dur > 1e-4f) ? std::min(animTime, dur) : 0.0f;

        if (mainLoaded)
        {
            if (mainIsNodeVfx)
            {
                mainNodeAsset.Evaluate(clipIdx, evalT);
            }
            else if (skinnedAnims && clipIdx >= 0 && clipIdx < skinnedAnimCount)
            {
                PoseModelSmooth(skinnedModel, skinnedAnims[clipIdx], evalT, poseScratch);
            }
        }

        // Update VFX GLB overlay
        if (vfxOverlayOn && vfxAsset.loaded)
        {
            float vDur = (vfxClipIdx >= 0 && vfxClipIdx < static_cast<int>(vfxAsset.clips.size()))
                ? vfxAsset.clips[vfxClipIdx].duration : 0.0f;
            if (playing && vDur > 1e-4f)
            {
                if (dur > 1e-4f)
                {
                    float trigT = vfxTriggerFrac * dur;
                    float localT = evalT - trigT;
                    if (localT < 0.0f) localT += dur;
                    vfxClock = (localT <= vDur) ? localT : vDur;
                }
                else
                {
                    vfxClock = std::fmod(vfxClock + dt * speed, vDur + 0.25f);
                }
            }
            vfxAsset.Evaluate(vfxClipIdx, std::min(vfxClock, vDur));
        }

        // Update built-in GPU Breath VFX
        if (gpuVfxMode >= 0)
        {
            gpuVfx.presetIdx = gpuVfxMode;
            float cycleDur = 3.2f;
            if (playing)
            {
                gpuVfxTime += dt * speed;
                if (gpuVfxTime > cycleDur) { gpuVfxTime = 0.0f; gpuVfx.Reset(); }
            }
            Vector3 origin{ 0.0f, 0.9f, 0.45f };
            Vector3 dir{ 0.0f, -0.18f, 1.0f };
            if (mainLoaded && !mainIsNodeVfx)
            {
                const ModelAnimation* aPtr = (skinnedAnims && clipIdx >= 0 && clipIdx < skinnedAnimCount)
                    ? &skinnedAnims[clipIdx] : nullptr;
                int fr = (aPtr && aPtr->frameCount > 0)
                    ? std::clamp(static_cast<int>(std::round(evalT / kRaylibBakeDt)), 0, aPtr->frameCount - 1) : 0;
                BreathVfxSystem::GetMuzzleFromBone(skinnedModel, aPtr, fr, MatrixIdentity(), origin, dir);
            }
            if (playing && dt > 0.0f)
            {
                gpuVfx.Step(std::min(dt * speed, 0.05f), origin, dir, gpuVfxTime, cycleDur, true);
            }
        }
    }

    void RenderScene(int screenW, int screenH)
    {
        EnsureOffscreen(screenW, screenH);
        Camera3D cam = BuildCamera();

        Color bgCol = (bgMode == 0) ? Color{ 24, 28, 40, 255 }
                    : (bgMode == 1) ? Color{ 46, 52, 68, 255 }
                                    : Color{ 226, 232, 240, 255 };
        Vector3 lightDir = Vector3Normalize({ 0.55f, 0.85f, 0.42f });

        Vector3 p0{}, c0{}, p1{}, c1{};
        float pw0 = 0.0f, pw1 = 0.0f;
        if (gpuVfxMode >= 0)
        {
            p0 = gpuVfx.mouthLightPos; c0 = gpuVfx.mouthLightColor; pw0 = gpuVfx.mouthLightPower;
            p1 = gpuVfx.groundLightPos; c1 = gpuVfx.groundLightColor; pw1 = gpuVfx.groundLightPower;
        }
        else if (vfxOverlayOn)
        {
            p0 = { 0.0f, 0.8f + vfxOffsetY, 0.5f + vfxOffsetZ };
            c0 = { 1.0f, 0.55f, 0.25f };
            pw0 = 0.85f;
        }

        lit.SetLighting(lightDir, true, celShading, p0, c0, pw0, p1, c1, pw1);
        instLit.SetLighting(lightDir, true, celShading, p0, c0, pw0, p1, c1, pw1);

        // Pass 1: Render main model + VFX GLB onto transparent offscreen RT for crisp 2px 3D Ink Outline
        BeginTextureMode(offscreen);
        ClearBackground(Color{ 0, 0, 0, 0 });
        BeginMode3D(cam);
        if (mainLoaded)
        {
            if (mainIsNodeVfx)
            {
                mainNodeAsset.Draw(MatrixIdentity(), lit.shader, lit.useSkinLoc, lit.enableLitLoc,
                    lit.hasEmisLoc, lit.emisFacLoc, true);
            }
            else
            {
                int useSkin = (skinnedModel.boneCount > 0) ? 1 : 0;
                if (lit.useSkinLoc >= 0) SetShaderValue(lit.shader, lit.useSkinLoc, &useSkin, SHADER_UNIFORM_INT);
                int hasEmis = (!mainMeta.matEmissive.empty() && mainMeta.matEmissive[0].hasEmissiveTex) ? 1 : 0;
                Vector3 ef = (!mainMeta.matEmissive.empty()) ? mainMeta.matEmissive[0].emissiveFactor : Vector3{ 0, 0, 0 };
                if (lit.hasEmisLoc >= 0) SetShaderValue(lit.shader, lit.hasEmisLoc, &hasEmis, SHADER_UNIFORM_INT);
                if (lit.emisFacLoc >= 0) SetShaderValue(lit.shader, lit.emisFacLoc, &ef, SHADER_UNIFORM_VEC3);
                DrawModel(skinnedModel, { 0, 0, 0 }, 1.0f, WHITE);
                if (wireOverlay) DrawModelWires(skinnedModel, { 0, 0, 0 }, 1.0f, Color{ 0, 255, 180, 140 });
                int z = 0; Vector3 z3{ 0, 0, 0 };
                if (lit.hasEmisLoc >= 0) SetShaderValue(lit.shader, lit.hasEmisLoc, &z, SHADER_UNIFORM_INT);
                if (lit.emisFacLoc >= 0) SetShaderValue(lit.shader, lit.emisFacLoc, &z3, SHADER_UNIFORM_VEC3);
            }
        }
        if (vfxOverlayOn && vfxAsset.loaded)
        {
            Matrix vfxMat = MatrixTranslate(0.0f, vfxOffsetY, vfxOffsetZ);
            vfxAsset.Draw(vfxMat, lit.shader, lit.useSkinLoc, lit.enableLitLoc,
                lit.hasEmisLoc, lit.emisFacLoc, true);
        }
        if (gpuVfxMode >= 0)
        {
            gpuVfx.DrawVoxelsInstanced(instLit.shader, instLit.useSkinLoc, instLit.enableLitLoc, true);
        }
        EndMode3D();
        EndTextureMode();

        // Pass 2: Composite studio floor + outlined offscreen sprite + additive VFX glows
        ClearBackground(bgCol);
        BeginMode3D(cam);
        Vector3 sz = Vector3Subtract(mainBounds.max, mainBounds.min);
        float span = std::max({ sz.x, sz.z, 1.5f });
        DrawStudioFloor(bgMode != 2, showGrid, showRefBar, span);
        EndMode3D();

        float texel[2] = { 1.0f / static_cast<float>(rtW), 1.0f / static_cast<float>(rtH) };
        float radius = inkOutline ? 2.0f : 0.0f;
        float outCol[4] = { 18.0f / 255.0f, 10.0f / 255.0f, 22.0f / 255.0f, 1.0f };
        SetShaderValue(outlineShader, outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
        SetShaderValue(outlineShader, outlineRadiusLoc, &radius, SHADER_UNIFORM_FLOAT);
        SetShaderValue(outlineShader, outlineColorLoc, outCol, SHADER_UNIFORM_VEC4);

        BeginShaderMode(outlineShader);
        DrawTextureRec(offscreen.texture,
            { 0.0f, 0.0f, static_cast<float>(rtW), -static_cast<float>(rtH) },
            { 0.0f, 0.0f }, WHITE);
        EndShaderMode();

        if (gpuVfxMode >= 0)
        {
            BeginMode3D(cam);
            gpuVfx.DrawAdditiveGlows(cam);
            EndMode3D();
        }
    }

    // Simple clickable button helper
    static bool UiButton(Rectangle r, const char* label, bool active = false, Color accent = Color{ 62, 138, 220, 255 })
    {
        Vector2 m = GetMousePosition();
        bool hov = CheckCollisionPointRec(m, r);
        Color bg = active ? accent : (hov ? Color{ 64, 74, 96, 235 } : Color{ 36, 42, 56, 220 });
        DrawRectangleRounded(r, 0.18f, 4, bg);
        DrawRectangleRoundedLinesEx(r, 0.18f, 4, 1.0f, active ? Color{ 165, 225, 255, 255 } : Color{ 82, 94, 120, 200 });
        int tw = MeasureText(label, 13);
        DrawText(label, static_cast<int>(r.x + (r.width - tw) * 0.5f), static_cast<int>(r.y + (r.height - 13) * 0.5f), 13, WHITE);
        return hov && IsMouseButtonPressed(MOUSE_BUTTON_LEFT);
    }

    void DrawHudAndInteract(int W, int H)
    {
        if (!showHud)
        {
            DrawRectangle(10, 10, 210, 24, Color{ 20, 24, 34, 180 });
            DrawText("[Tab] Show HUD  |  [O] Open GLB", 18, 16, 12, Color{ 195, 210, 230, 255 });
            return;
        }

        Vector2 mouse = GetMousePosition();

        // --- Empty state center drop card ---
        if (!mainLoaded)
        {
            Rectangle card{ W * 0.5f - 230.0f, H * 0.5f - 70.0f, 460.0f, 140.0f };
            DrawRectangleRounded(card, 0.10f, 6, Color{ 20, 25, 36, 225 });
            DrawRectangleRoundedLinesEx(card, 0.10f, 6, 1.5f, Color{ 95, 165, 240, 220 });
            DrawText("VOXEL MODEL & VFX VIEWER", static_cast<int>(card.x + 95), static_cast<int>(card.y + 22), 20, WHITE);
            DrawText("Drag & Drop any .glb (Model or VFX) or folder here", static_cast<int>(card.x + 56), static_cast<int>(card.y + 56), 14, Color{ 185, 205, 230, 255 });
            if (UiButton({ card.x + 150, card.y + 88, 160, 32 }, "Open GLB File [O]", true))
            {
                std::string chosen = OpenGlbFileDialogUtf8();
                if (!chosen.empty()) LoadMainAsset(fs::u8path(chosen));
            }
        }

        // --- Left Sidebar (260px) ---
        const float sideW = 264.0f;
        Rectangle sideRect{ 8.0f, 8.0f, sideW, static_cast<float>(H - 84) };
        DrawRectangleRounded(sideRect, 0.03f, 4, Color{ 18, 22, 32, 224 });
        DrawRectangleRoundedLinesEx(sideRect, 0.03f, 4, 1.0f, Color{ 68, 78, 104, 210 });

        float y = 18.0f;
        DrawText("VOXEL ASSET VIEWER", 20, static_cast<int>(y), 15, Color{ 140, 225, 210, 255 });
        y += 24.0f;

        if (UiButton({ 18, y, 120, 26 }, "Open GLB [O]", true))
        {
            std::string initDir = mainPath.empty() ? "" : mainPath.parent_path().u8string();
            std::string chosen = OpenGlbFileDialogUtf8(initDir);
            if (!chosen.empty()) LoadMainAsset(fs::u8path(chosen));
        }
        if (UiButton({ 144, y, 118, 26 }, "Open VFX...", vfxOverlayOn, Color{ 210, 105, 40, 255 }))
        {
            std::string initDir = mainPath.empty() ? "" : mainPath.parent_path().u8string();
            std::string chosen = OpenGlbFileDialogUtf8(initDir);
            if (!chosen.empty()) LoadVfxOverlay(fs::u8path(chosen));
        }
        y += 34.0f;

        // Clips Section
        int nClips = ClipCount();
        DrawText(TextFormat("CLIPS (%d)", nClips), 20, static_cast<int>(y), 12, Color{ 140, 165, 200, 255 });
        y += 18.0f;
        int maxShowClips = std::min(nClips, 8);
        for (int i = 0; i < maxShowClips; ++i)
        {
            std::string cname = (i < static_cast<int>(mainMeta.clips.size())) ? mainMeta.clips[i].name : ("Clip " + std::to_string(i));
            float cdur = (i < static_cast<int>(mainMeta.clips.size())) ? mainMeta.clips[i].duration : 0.0f;
            bool cloop = (i < static_cast<int>(mainMeta.clips.size())) ? mainMeta.clips[i].loop : true;
            char lbl[96];
            std::snprintf(lbl, sizeof(lbl), "%d: %s (%.2fs%s)", i, TruncateLabel(cname, 15).c_str(), cdur, cloop ? " L" : "");
            if (UiButton({ 18, y, 244, 22 }, lbl, i == clipIdx))
                SelectClip(i);
            y += 25.0f;
        }
        if (nClips == 0)
        {
            DrawText("(Static / No clips)", 24, static_cast<int>(y), 12, Color{ 125, 135, 155, 255 });
            y += 20.0f;
        }
        y += 8.0f;

        // VFX Overlay Section
        DrawText("VFX PREVIEW", 20, static_cast<int>(y), 12, Color{ 245, 175, 105, 255 });
        y += 18.0f;
        const char* gpuNames[5] = { "GPU Breath: OFF [F]", "GPU: Fire Breath [F]", "GPU: Ice Breath [F]", "GPU: Poison [F]", "GPU: Dark [F]" };
        if (UiButton({ 18, y, 244, 24 }, gpuNames[gpuVfxMode + 1], gpuVfxMode >= 0, Color{ 215, 95, 35, 255 }))
        {
            gpuVfxMode = (gpuVfxMode >= 3) ? -1 : (gpuVfxMode + 1);
            gpuVfx.Reset(); gpuVfxTime = 0.0f;
        }
        y += 28.0f;

        if (vfxOverlayOn)
        {
            std::string vname = "VFX ON: " + TruncateLabel(vfxPath.filename().u8string(), 19);
            if (UiButton({ 18, y, 186, 22 }, vname.c_str(), true, Color{ 205, 85, 35, 255 }))
                vfxClock = 0.0f;
            if (UiButton({ 208, y, 54, 22 }, "Clear", false))
                UnloadVfxOverlay();
            y += 25.0f;

            // Trigger frac & Z offset quick steppers
            char tbuf[48];
            std::snprintf(tbuf, sizeof(tbuf), "Trig: %.2f", vfxTriggerFrac);
            DrawText(tbuf, 20, static_cast<int>(y + 4), 12, Color{ 210, 215, 225, 255 });
            if (UiButton({ 94, y, 26, 20 }, "-")) vfxTriggerFrac = std::max(0.0f, vfxTriggerFrac - 0.05f);
            if (UiButton({ 124, y, 26, 20 }, "+")) vfxTriggerFrac = std::min(0.90f, vfxTriggerFrac + 0.05f);
            std::snprintf(tbuf, sizeof(tbuf), "Z:%.1f", vfxOffsetZ);
            DrawText(tbuf, 158, static_cast<int>(y + 4), 12, Color{ 210, 215, 225, 255 });
            if (UiButton({ 204, y, 26, 20 }, "-")) vfxOffsetZ -= 0.2f;
            if (UiButton({ 234, y, 26, 20 }, "+")) vfxOffsetZ += 0.2f;
            y += 26.0f;
        }

        // Detected VFX GLBs in folder (wheel-scrollable)
        if (!folderVfx.empty())
        {
            DrawText(TextFormat("FOLDER VFX (%zu) [Shift=Solo]", folderVfx.size()), 20, static_cast<int>(y), 11, Color{ 225, 165, 115, 255 });
            y += 16.0f;
            int maxVfxShow = std::min(static_cast<int>(folderVfx.size()), 4);
            float vfxBoxH = static_cast<float>(maxVfxShow) * 24.0f;
            if (CheckCollisionPointRec(mouse, { sideRect.x, y, sideRect.width, vfxBoxH }))
            {
                float mw = GetMouseWheelMove();
                if (mw != 0.0f)
                {
                    vfxScroll -= static_cast<int>(mw);
                    int maxSc = std::max(0, static_cast<int>(folderVfx.size()) - maxVfxShow);
                    vfxScroll = std::clamp(vfxScroll, 0, maxSc);
                }
            }
            for (int row = 0; row < maxVfxShow; ++row)
            {
                int i = vfxScroll + row;
                if (i >= static_cast<int>(folderVfx.size())) break;
                bool active = vfxOverlayOn && (folderVfx[i].path == vfxPath);
                std::string lbl = TruncateLabel(folderVfx[i].label, 28);
                if (UiButton({ 18, y, 244, 21 }, lbl.c_str(), active, Color{ 205, 95, 38, 255 }))
                {
                    if (IsKeyDown(KEY_LEFT_SHIFT) || IsKeyDown(KEY_RIGHT_SHIFT) || !mainLoaded)
                        LoadMainAsset(folderVfx[i].path, false);
                    else if (active)
                        UnloadVfxOverlay();
                    else
                        LoadVfxOverlay(folderVfx[i].path);
                }
                y += 24.0f;
            }
            y += 6.0f;
        }

        // Folder Models Browser (fills remaining sidebar height)
        if (!folderModels.empty() && y + 36.0f < sideRect.y + sideRect.height)
        {
            DrawText(TextFormat("FOLDER MODELS (%zu)", folderModels.size()), 20, static_cast<int>(y), 11, Color{ 140, 175, 215, 255 });
            y += 16.0f;
            int visibleRows = std::max(1, static_cast<int>((sideRect.y + sideRect.height - y - 8.0f) / 24.0f));
            if (CheckCollisionPointRec(mouse, { sideRect.x, y, sideRect.width, sideRect.y + sideRect.height - y }))
            {
                float mw = GetMouseWheelMove();
                if (mw != 0.0f)
                {
                    modelScroll -= static_cast<int>(mw);
                    int maxSc = std::max(0, static_cast<int>(folderModels.size()) - visibleRows);
                    modelScroll = std::clamp(modelScroll, 0, maxSc);
                }
            }
            for (int row = 0; row < visibleRows; ++row)
            {
                int idx = modelScroll + row;
                if (idx >= static_cast<int>(folderModels.size())) break;
                bool active = mainLoaded && (folderModels[idx].path == mainPath);
                std::string lbl = TruncateLabel(folderModels[idx].label, 28);
                if (UiButton({ 18, y, 244, 21 }, lbl.c_str(), active))
                    LoadMainAsset(folderModels[idx].path, false);
                y += 24.0f;
            }
        }

        // --- Top-Right Asset QA Inspector Card ---
        if (mainLoaded)
        {
            Rectangle qa{ static_cast<float>(W - 294), 8.0f, 286.0f, 152.0f };
            DrawRectangleRounded(qa, 0.05f, 4, Color{ 18, 22, 32, 220 });
            DrawRectangleRoundedLinesEx(qa, 0.05f, 4, 1.0f, Color{ 68, 78, 104, 210 });
            int rx = static_cast<int>(qa.x + 12);
            int ry = static_cast<int>(qa.y + 10);

            DrawText(TruncateLabel(mainPath.filename().u8string(), 30).c_str(), rx, ry, 14, WHITE);
            ry += 20;
            Vector3 sz = Vector3Subtract(mainBounds.max, mainBounds.min);
            DrawText(TextFormat("Size: %.3fm W x %.3fm H x %.3fm L", sz.x, sz.y, sz.z), rx, ry, 12, Color{ 195, 220, 245, 255 });
            ry += 17;
            if (mainMeta.estimatedVoxPerMeter > 1.0f)
                DrawText(TextFormat("Density: ~%.0f vox/m  |  File: %s", mainMeta.estimatedVoxPerMeter, FormatBytes(mainMeta.fileSizeBytes).c_str()), rx, ry, 12, Color{ 185, 235, 200, 255 });
            else
                DrawText(TextFormat("File: %s", FormatBytes(mainMeta.fileSizeBytes).c_str()), rx, ry, 12, Color{ 185, 235, 200, 255 });
            ry += 17;
            DrawText(TextFormat("Tris: %d  Verts: %d  Bones: %d", mainMeta.totalTriangles, mainMeta.totalVertices, mainMeta.jointCount), rx, ry, 12, Color{ 205, 212, 226, 255 });
            ry += 17;
            bool groundOk = (mainBounds.min.y >= -0.015f && mainBounds.min.y <= 0.025f);
            Color gCol = groundOk ? Color{ 115, 235, 145, 255 } : Color{ 255, 195, 90, 255 };
            DrawText(TextFormat("Ground minY: %+.4fm (%s)", mainBounds.min.y, groundOk ? "OK" : "OFFSET"), rx, ry, 12, gCol);
            ry += 17;
            DrawText(TextFormat("Emissive: %s  |  Mode: %s",
                (!mainMeta.matEmissive.empty() && mainMeta.matEmissive[0].hasEmissiveTex) ? "YES" : "NO",
                mainIsNodeVfx ? "Node-TRS" : "Skinned"), rx, ry, 12, Color{ 180, 195, 220, 255 });
            ry += 17;
            DrawText(TextFormat("FPS: %d  |  Cam: %s (yaw %.0f pitch %.0f)", GetFPS(), ortho ? "Ortho" : "Persp", camYawDeg, camPitchDeg), rx, ry, 12, Color{ 150, 175, 205, 255 });
        }

        // --- Bottom Playback & Camera Bar ---
        Rectangle bot{ 8.0f, static_cast<float>(H - 68), static_cast<float>(W - 16), 60.0f };
        DrawRectangleRounded(bot, 0.08f, 4, Color{ 18, 22, 32, 228 });
        DrawRectangleRoundedLinesEx(bot, 0.08f, 4, 1.0f, Color{ 68, 78, 104, 210 });

        float bx = 18.0f;
        float by1 = bot.y + 6.0f;
        if (UiButton({ bx, by1, 66, 22 }, playing ? "Pause" : "Play", playing)) playing = !playing;
        bx += 70.0f;
        if (UiButton({ bx, by1, 24, 22 }, "<")) { playing = false; animTime = std::max(0.0f, animTime - 1.0f / 24.0f); }
        bx += 28.0f;
        if (UiButton({ bx, by1, 24, 22 }, ">")) { playing = false; animTime = std::min(CurrentClipDuration(), animTime + 1.0f / 24.0f); }
        bx += 30.0f;
        if (UiButton({ bx, by1, 44, 22 }, "0.25x", std::fabs(speed - 0.25f) < 0.01f)) speed = 0.25f;
        bx += 48.0f;
        if (UiButton({ bx, by1, 38, 22 }, "0.5x", std::fabs(speed - 0.5f) < 0.01f)) speed = 0.5f;
        bx += 42.0f;
        if (UiButton({ bx, by1, 36, 22 }, "1.0x", std::fabs(speed - 1.0f) < 0.01f)) speed = 1.0f;
        bx += 42.0f;
        if (UiButton({ bx, by1, 50, 22 }, loopOverride ? "Loop" : "Once", loopOverride)) loopOverride = !loopOverride;
        bx += 58.0f;

        // Timeline Scrubber
        float dur = CurrentClipDuration();
        Rectangle scrub{ bx, by1 + 3.0f, std::max(120.0f, bot.x + bot.width - bx - 175.0f), 16.0f };
        DrawRectangleRounded(scrub, 0.35f, 4, Color{ 42, 48, 64, 255 });
        float frac = (dur > 1e-4f) ? std::clamp(animTime / dur, 0.0f, 1.0f) : 0.0f;
        DrawRectangleRounded({ scrub.x, scrub.y, scrub.width * frac, scrub.height }, 0.35f, 4, Color{ 80, 175, 245, 255 });
        if (vfxOverlayOn && dur > 1e-4f)
        {
            float tx = scrub.x + scrub.width * vfxTriggerFrac;
            DrawLineEx({ tx, scrub.y - 2.0f }, { tx, scrub.y + scrub.height + 2.0f }, 2.0f, Color{ 255, 145, 50, 255 });
        }
        if (dur > 1e-4f && CheckCollisionPointRec(mouse, scrub) && IsMouseButtonDown(MOUSE_BUTTON_LEFT))
        {
            playing = false;
            float nf = std::clamp((mouse.x - scrub.x) / scrub.width, 0.0f, 1.0f);
            animTime = nf * dur;
        }
        int curF = static_cast<int>(std::round(std::min(animTime, dur) * 24.0f));
        int totF = static_cast<int>(std::round(dur * 24.0f));
        DrawText(TextFormat("f%02d/%02d (%.2f/%.2fs)", curF, totF, std::min(animTime, dur), dur),
            static_cast<int>(scrub.x + scrub.width + 10.0f), static_cast<int>(by1 + 4.0f), 12, Color{ 210, 222, 240, 255 });

        // Row 2: Camera & Shading Toggles
        float by2 = bot.y + 33.0f;
        float cx = 18.0f;
        if (UiButton({ cx, by2, 70, 21 }, "Quarter Q")) { camYawDeg = 35.0f; camPitchDeg = 20.0f; ReframeCamera(); } cx += 74;
        if (UiButton({ cx, by2, 54, 21 }, "Front 1"))   { camYawDeg = 0.0f;  camPitchDeg = 8.0f;  ReframeCamera(); } cx += 58;
        if (UiButton({ cx, by2, 50, 21 }, "Side 2"))    { camYawDeg = 90.0f; camPitchDeg = 8.0f;  ReframeCamera(); } cx += 54;
        if (UiButton({ cx, by2, 50, 21 }, "Back 3"))    { camYawDeg = 180.0f;camPitchDeg = 12.0f; ReframeCamera(); } cx += 54;
        if (UiButton({ cx, by2, 46, 21 }, "Top 4"))     { camYawDeg = 0.0f;  camPitchDeg = 84.0f; ReframeCamera(); } cx += 54;
        if (UiButton({ cx, by2, 62, 21 }, ortho ? "Ortho P" : "Persp P", ortho)) ortho = !ortho; cx += 66;
        if (UiButton({ cx, by2, 52, 21 }, "Ink K", inkOutline)) inkOutline = !inkOutline; cx += 56;
        if (UiButton({ cx, by2, 52, 21 }, celShading ? "Cel C" : "Lit C", celShading)) celShading = !celShading; cx += 56;
        if (UiButton({ cx, by2, 56, 21 }, "Grid G", showGrid)) showGrid = !showGrid; cx += 60;
        if (UiButton({ cx, by2, 48, 21 }, "BG B", bgMode != 0)) bgMode = (bgMode + 1) % 3; cx += 52;
        if (UiButton({ cx, by2, 54, 21 }, "Wire W", wireOverlay)) wireOverlay = !wireOverlay; cx += 58;
        if (UiButton({ cx, by2, 60, 21 }, "Orbit R", autoOrbit)) autoOrbit = !autoOrbit; cx += 64;
        if (UiButton({ cx, by2, 74, 21 }, "Shot [S]", false, Color{ 60, 165, 110, 255 })) SaveScreenshotAuto();

        // Status Toast
        if (statusTimer > 0.0f && !statusBanner.empty())
        {
            int tw = MeasureText(statusBanner.c_str(), 14);
            Rectangle toast{ W * 0.5f - (tw + 28) * 0.5f, 12.0f, static_cast<float>(tw + 28), 28.0f };
            DrawRectangleRounded(toast, 0.25f, 4, Color{ 20, 32, 48, 235 });
            DrawRectangleRoundedLinesEx(toast, 0.25f, 4, 1.0f, Color{ 100, 210, 185, 240 });
            DrawText(statusBanner.c_str(), static_cast<int>(toast.x + 14), static_cast<int>(toast.y + 7), 14, Color{ 215, 250, 240, 255 });
        }
    }

    void SaveScreenshotAuto()
    {
        fs::path outDir = mainPath.empty() ? fs::current_path() : mainPath.parent_path();
        std::string stem = mainPath.empty() ? "voxel_shot" : mainPath.stem().u8string();
        std::string fname = stem + "_shot.png";
        for (int i = 1; i < 100; ++i)
        {
            if (!fs::exists(outDir / fname)) break;
            fname = stem + "_shot_" + std::to_string(i) + ".png";
        }
        fs::path full = outDir / fname;
        Image img = LoadImageFromScreen();
        bool ok = ExportImage(img, WidePathToRaylibPath(full.wstring()).c_str());
        UnloadImage(img);
        SetStatus(ok ? ("Saved screenshot: " + fname) : ("Failed to save: " + fname), 4.0f);
    }

    void HandleInput(int W, int H)
    {
        // Drag & Drop support (.glb, multiple .glb, or folder!)
        if (IsFileDropped())
        {
            FilePathList dropped = LoadDroppedFiles();
            std::vector<fs::path> models, vfxs;
            for (unsigned int i = 0; i < dropped.count; ++i)
            {
                fs::path p = fs::u8path(dropped.paths[i]);
                std::error_code ec;
                if (fs::is_directory(p, ec))
                {
                    ScanFolderForAssets(p);
                    if (!folderModels.empty()) models.push_back(folderModels[0].path);
                    else if (!folderVfx.empty()) vfxs.push_back(folderVfx[0].path);
                }
                else if (IsGlbPath(p))
                {
                    if (IsLikelyVfxPath(p)) vfxs.push_back(p);
                    else models.push_back(p);
                }
            }
            UnloadDroppedFiles(dropped);

            if (!models.empty())
            {
                LoadMainAsset(models[0], true);
                if (!vfxs.empty()) LoadVfxOverlay(vfxs[0]);
            }
            else if (!vfxs.empty())
            {
                if (mainLoaded && !mainIsNodeVfx && !IsKeyDown(KEY_LEFT_SHIFT))
                    LoadVfxOverlay(vfxs[0]);
                else
                    LoadMainAsset(vfxs[0], true);
            }
        }

        // Keyboard shortcuts
        if (IsKeyPressed(KEY_TAB)) showHud = !showHud;
        if (IsKeyPressed(KEY_O))
        {
            std::string initDir = mainPath.empty() ? "" : mainPath.parent_path().u8string();
            std::string chosen = OpenGlbFileDialogUtf8(initDir);
            if (!chosen.empty()) LoadMainAsset(fs::u8path(chosen));
        }
        if (IsKeyPressed(KEY_SPACE)) playing = !playing;
        if (IsKeyPressed(KEY_L)) loopOverride = !loopOverride;
        if (IsKeyPressed(KEY_K)) inkOutline = !inkOutline;
        if (IsKeyPressed(KEY_C)) celShading = !celShading;
        if (IsKeyPressed(KEY_G)) showGrid = !showGrid;
        if (IsKeyPressed(KEY_B)) bgMode = (bgMode + 1) % 3;
        if (IsKeyPressed(KEY_W)) wireOverlay = !wireOverlay;
        if (IsKeyPressed(KEY_P)) ortho = !ortho;
        if (IsKeyPressed(KEY_R)) autoOrbit = !autoOrbit;
        if (IsKeyPressed(KEY_S)) SaveScreenshotAuto();
        if (IsKeyPressed(KEY_F))
        {
            gpuVfxMode = (gpuVfxMode >= 3) ? -1 : (gpuVfxMode + 1);
            gpuVfx.Reset(); gpuVfxTime = 0.0f;
        }
        if (IsKeyPressed(KEY_V))
        {
            if (vfxOverlayOn) UnloadVfxOverlay();
            else if (!folderVfx.empty()) LoadVfxOverlay(folderVfx[0].path);
        }
        if (IsKeyPressed(KEY_Q) || IsKeyPressed(KEY_HOME)) { camYawDeg = 35.0f; camPitchDeg = 20.0f; ReframeCamera(); }
        if (IsKeyPressed(KEY_ONE))   { camYawDeg = 0.0f;   camPitchDeg = 8.0f;  ReframeCamera(); }
        if (IsKeyPressed(KEY_TWO))   { camYawDeg = 90.0f;  camPitchDeg = 8.0f;  ReframeCamera(); }
        if (IsKeyPressed(KEY_THREE)) { camYawDeg = 180.0f; camPitchDeg = 12.0f; ReframeCamera(); }
        if (IsKeyPressed(KEY_FOUR))  { camYawDeg = 0.0f;   camPitchDeg = 84.0f; ReframeCamera(); }
        if (IsKeyPressed(KEY_LEFT_BRACKET))  SelectClip(clipIdx - 1);
        if (IsKeyPressed(KEY_RIGHT_BRACKET)) SelectClip(clipIdx + 1);
        if (IsKeyPressed(KEY_COMMA))  { playing = false; animTime = std::max(0.0f, animTime - 1.0f / 24.0f); }
        if (IsKeyPressed(KEY_PERIOD)) { playing = false; animTime = std::min(CurrentClipDuration(), animTime + 1.0f / 24.0f); }

        // Up/Down switches models in folder
        if (!folderModels.empty() && (IsKeyPressed(KEY_UP) || IsKeyPressed(KEY_DOWN)))
        {
            int cur = -1;
            for (int i = 0; i < static_cast<int>(folderModels.size()); ++i)
                if (folderModels[i].path == mainPath) { cur = i; break; }
            int next = (cur < 0) ? 0 : (cur + (IsKeyPressed(KEY_DOWN) ? 1 : -1) + static_cast<int>(folderModels.size())) % static_cast<int>(folderModels.size());
            LoadMainAsset(folderModels[next].path, false);
        }

        // Camera Mouse Orbit / Pan / Zoom (only when not hovering HUD panels)
        Vector2 m = GetMousePosition();
        bool onHud = showHud && (m.x < 280.0f || m.y > H - 74.0f || (mainLoaded && m.x > W - 302.0f && m.y < 168.0f));
        if (!onHud)
        {
            if (IsMouseButtonDown(MOUSE_BUTTON_LEFT))
            {
                Vector2 d = GetMouseDelta();
                camYawDeg -= d.x * 0.45f;
                camPitchDeg = std::clamp(camPitchDeg + d.y * 0.35f, -80.0f, 85.0f);
                autoOrbit = false;
            }
            if (IsMouseButtonDown(MOUSE_BUTTON_RIGHT) || IsMouseButtonDown(MOUSE_BUTTON_MIDDLE))
            {
                Vector2 d = GetMouseDelta();
                float panScale = camDist * 0.0018f;
                float yaw = camYawDeg * DEG2RAD;
                Vector3 right{ std::cos(yaw), 0.0f, -std::sin(yaw) };
                camTarget.x -= right.x * d.x * panScale;
                camTarget.z -= right.z * d.x * panScale;
                camTarget.y += d.y * panScale;
            }
            float wheel = GetMouseWheelMove();
            if (wheel != 0.0f)
            {
                camDist = std::clamp(camDist * (wheel > 0 ? 0.88f : 1.13f), 0.5f, 32.0f);
            }
        }
    }
};

} // namespace

int main(int argc, char** argv)
{
    std::string argModel, argVfx, argCapture;
    int argClip = 0;
    float argTime = -1.0f;
    float argVfxTime = -1.0f;
    int argGpuVfx = -1;
    float argYaw = 35.0f, argPitch = 20.0f;
    bool customCam = false;

    for (int i = 1; i < argc; ++i)
    {
        std::string a = argv[i];
        if (a == "--vfx" && i + 1 < argc) argVfx = argv[++i];
        else if (a == "--capture" && i + 1 < argc) argCapture = argv[++i];
        else if (a == "--clip" && i + 1 < argc) argClip = std::atoi(argv[++i]);
        else if (a == "--time" && i + 1 < argc) argTime = static_cast<float>(std::atof(argv[++i]));
        else if (a == "--vfx-time" && i + 1 < argc) argVfxTime = static_cast<float>(std::atof(argv[++i]));
        else if (a == "--gpu-vfx" && i + 1 < argc) argGpuVfx = std::atoi(argv[++i]);
        else if (a == "--cam-yaw" && i + 1 < argc) { argYaw = static_cast<float>(std::atof(argv[++i])); customCam = true; }
        else if (a == "--cam-pitch" && i + 1 < argc) { argPitch = static_cast<float>(std::atof(argv[++i])); customCam = true; }
        else if (a.rfind("--", 0) != 0)
        {
            if (argModel.empty()) argModel = a;
            else if (argVfx.empty()) argVfx = a;
        }
    }

    bool headless = !argCapture.empty();
    unsigned int flags = FLAG_MSAA_4X_HINT | (headless ? FLAG_WINDOW_HIDDEN : FLAG_WINDOW_RESIZABLE);
    SetConfigFlags(flags);
    SetTraceLogLevel(LOG_WARNING);
    InitWindow(1360, 820, "Voxel Model & VFX Viewer");
    SetTargetFPS(60);

    ViewerApp app;
    app.lit.Load(kLitVs, kLitFs);
    app.instLit.Load(kInstVs, kLitFs);
    app.instLit.shader.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(app.instLit.shader, "instanceTransform");
    app.outlineShader = LoadShaderFromMemory(nullptr, kOutlineFs);
    app.outlineTexelLoc = GetShaderLocation(app.outlineShader, "texelSize");
    app.outlineRadiusLoc = GetShaderLocation(app.outlineShader, "outlineRadius");
    app.outlineColorLoc = GetShaderLocation(app.outlineShader, "outlineColor");
    app.gpuVfx.Init();

    if (!argModel.empty())
    {
        fs::path mp(argModel);
        if (fs::is_directory(mp))
        {
            app.ScanFolderForAssets(mp);
            if (!app.folderModels.empty()) app.LoadMainAsset(app.folderModels[0].path, false);
        }
        else
        {
            app.LoadMainAsset(mp, true);
        }
    }
    else
    {
        // Auto-discover bundled models/ next to the .exe (Unicode-safe via GetModuleFileNameW, works from shortcuts!)
        std::string exeDirStr = GetExeDirUtf8();
        fs::path exeDir = exeDirStr.empty() ? fs::current_path() : fs::u8path(exeDirStr);
        fs::path modelsDir = exeDir / "models";
        if (fs::exists(modelsDir) && fs::is_directory(modelsDir))
            app.ScanFolderForAssets(modelsDir);
        else
            app.ScanFolderForAssets(exeDir);
        if (app.folderModels.empty())
            app.ScanFolderForAssets(fs::current_path());
        if (!app.folderModels.empty()) app.LoadMainAsset(app.folderModels[0].path, false);
    }

    if (!argVfx.empty()) app.LoadVfxOverlay(fs::path(argVfx));
    if (argClip > 0) app.SelectClip(argClip);
    if (customCam) { app.camYawDeg = argYaw; app.camPitchDeg = argPitch; }
    if (argGpuVfx >= 0) app.gpuVfxMode = argGpuVfx;

    if (headless)
    {
        const int capW = 1360, capH = 820;
        RenderTexture2D capRt = LoadRenderTexture(capW, capH);
        app.playing = false;
        float dur = app.CurrentClipDuration();
        app.animTime = (argTime >= 0.0f) ? argTime : (dur * 0.45f);
        if (app.vfxOverlayOn)
        {
            float vdur = (!app.vfxAsset.clips.empty()) ? app.vfxAsset.clips[0].duration : 0.0f;
            app.vfxClock = (argVfxTime >= 0.0f) ? argVfxTime : (vdur * 0.45f);
        }
        if (app.gpuVfxMode >= 0)
        {
            app.gpuVfx.presetIdx = app.gpuVfxMode;
            const ModelAnimation* aPtr = (app.skinnedAnims && app.clipIdx < app.skinnedAnimCount) ? &app.skinnedAnims[app.clipIdx] : nullptr;
            app.gpuVfx.SimulateToFraction(app.skinnedModel, aPtr, 0.50f, MatrixIdentity(), 3.2f);
        }
        app.UpdateSim(0.0f);
        // Render scene (Pass 1 updates app.offscreen, Pass 2 composites into capRt)
        app.EnsureOffscreen(capW, capH);
        BeginDrawing();
        app.RenderScene(capW, capH);
        EndDrawing();

        // Re-composite cleanly into capRt (RenderScene already rendered offscreen Pass 1; call RenderToRt)
        BeginTextureMode(capRt);
        {
            Camera3D cam = app.BuildCamera();
            Color bgCol = (app.bgMode == 0) ? Color{ 24, 28, 40, 255 }
                        : (app.bgMode == 1) ? Color{ 46, 52, 68, 255 }
                                            : Color{ 226, 232, 240, 255 };
            ClearBackground(bgCol);
            BeginMode3D(cam);
            Vector3 sz = Vector3Subtract(app.mainBounds.max, app.mainBounds.min);
            float span = std::max({ sz.x, sz.z, 1.5f });
            DrawStudioFloor(app.bgMode != 2, app.showGrid, app.showRefBar, span);
            EndMode3D();

            float texel[2] = { 1.0f / static_cast<float>(app.rtW), 1.0f / static_cast<float>(app.rtH) };
            float radius = app.inkOutline ? 2.0f : 0.0f;
            float outCol[4] = { 18.0f / 255.0f, 10.0f / 255.0f, 22.0f / 255.0f, 1.0f };
            SetShaderValue(app.outlineShader, app.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
            SetShaderValue(app.outlineShader, app.outlineRadiusLoc, &radius, SHADER_UNIFORM_FLOAT);
            SetShaderValue(app.outlineShader, app.outlineColorLoc, outCol, SHADER_UNIFORM_VEC4);
            BeginShaderMode(app.outlineShader);
            DrawTextureRec(app.offscreen.texture,
                { 0.0f, 0.0f, static_cast<float>(app.rtW), -static_cast<float>(app.rtH) },
                { 0.0f, 0.0f }, WHITE);
            EndShaderMode();
            if (app.gpuVfxMode >= 0)
            {
                BeginMode3D(cam);
                app.gpuVfx.DrawAdditiveGlows(cam);
                EndMode3D();
            }
            app.DrawHudAndInteract(capW, capH);
        }
        EndTextureMode();

        Image img = LoadImageFromTexture(capRt.texture);
        ImageFlipVertical(&img);
        bool ok = ExportImage(img, argCapture.c_str());
        UnloadImage(img);
        UnloadRenderTexture(capRt);
        std::cout << (ok ? "[CAPTURE] Saved " : "[CAPTURE] FAILED ") << argCapture << "\n";
    }
    else
    {
        while (!WindowShouldClose())
        {
            int W = GetScreenWidth();
            int H = GetScreenHeight();
            app.HandleInput(W, H);
            app.UpdateSim(GetFrameTime());

            BeginDrawing();
            app.RenderScene(W, H);
            app.DrawHudAndInteract(W, H);
            EndDrawing();
        }
    }

    app.UnloadMain();
    app.UnloadVfxOverlay();
    app.gpuVfx.Unload();
    if (app.offscreen.id > 0) UnloadRenderTexture(app.offscreen);
    app.lit.Unload();
    app.instLit.Unload();
    UnloadShader(app.outlineShader);
    CloseWindow();
    return 0;
}
