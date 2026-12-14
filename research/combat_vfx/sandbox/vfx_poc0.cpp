#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"
#include "voxel_instancing.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <tuple>
#include <vector>

namespace fs = std::filesystem;

extern "C" void __stdcall glFinish(void);

namespace {

constexpr float kVoxSize = 1.0f / 70.0f;
constexpr int kWidth = 1280;
constexpr int kHeight = 720;

struct Pcg32 {
    uint64_t state = 0x853c49e6748fea9bULL;
    uint64_t inc = 0xda3e39cb94b95bdbULL;

    explicit Pcg32(uint64_t seed) {
        state = 0U;
        inc = (seed << 1u) | 1u;
        NextU32();
        state += seed + 0x9e3779b97f4a7c15ULL;
        NextU32();
    }

    uint32_t NextU32() {
        uint64_t old = state;
        state = old * 6364136223846793005ULL + inc;
        uint32_t xorshifted = static_cast<uint32_t>(((old >> 18u) ^ old) >> 27u);
        uint32_t rot = static_cast<uint32_t>(old >> 59u);
        return (xorshifted >> rot) | (xorshifted << ((-rot) & 31u));
    }

    float Next01() {
        return static_cast<float>(NextU32() >> 8) / 16777216.0f;
    }

    float Range(float a, float b) { return a + (b - a) * Next01(); }
};

struct SweepData {
    std::string clip;
    int clipIndex = 0;
    float hz = 96.0f;
    float duration = 1.0f;
    float voxPerMeter = 70.0f;
    float speedThreshold = 2.5f;
    float peakT = 0.0f;
    float peakFrame24 = 0.0f;
    Vector3 guardAnchor{ 0.0f, 0.9f, 0.45f };
    std::vector<float> times;
    std::vector<Vector3> tip;
    std::vector<Vector3> base;
    std::vector<float> speed;
    std::vector<bool> activeGate;
};

// Minimal deterministic JSON reader for .sweep.json
class JsonScanner {
public:
    explicit JsonScanner(std::string src) : s_(std::move(src)) {}

    bool ParseSweep(SweepData& out) {
        SkipWs();
        if (!Consume('{')) return false;
        while (pos_ < s_.size()) {
            SkipWs();
            if (Peek() == '}') { ++pos_; return true; }
            std::string key;
            if (!ParseString(key)) return false;
            SkipWs();
            if (!Consume(':')) return false;
            SkipWs();
            if (key == "clip") {
                if (!ParseString(out.clip)) return false;
            } else if (key == "clip_index") {
                double v = 0; if (!ParseNumber(v)) return false; out.clipIndex = static_cast<int>(v);
            } else if (key == "hz") {
                double v = 0; if (!ParseNumber(v)) return false; out.hz = static_cast<float>(v);
            } else if (key == "duration") {
                double v = 0; if (!ParseNumber(v)) return false; out.duration = static_cast<float>(v);
            } else if (key == "vox_per_meter") {
                double v = 0; if (!ParseNumber(v)) return false; out.voxPerMeter = static_cast<float>(v);
            } else if (key == "speed_threshold_m_s") {
                double v = 0; if (!ParseNumber(v)) return false; out.speedThreshold = static_cast<float>(v);
            } else if (key == "peak_t") {
                double v = 0; if (!ParseNumber(v)) return false; out.peakT = static_cast<float>(v);
            } else if (key == "peak_frame_24") {
                double v = 0; if (!ParseNumber(v)) return false; out.peakFrame24 = static_cast<float>(v);
            } else if (key == "guard_anchor") {
                if (!ParseVec3(out.guardAnchor)) return false;
            } else if (key == "times") {
                if (!ParseFloatArray(out.times)) return false;
            } else if (key == "speed_m_s") {
                if (!ParseFloatArray(out.speed)) return false;
            } else if (key == "active_gate") {
                if (!ParseBoolArray(out.activeGate)) return false;
            } else if (key == "tip") {
                if (!ParseVec3Array(out.tip)) return false;
            } else if (key == "base") {
                if (!ParseVec3Array(out.base)) return false;
            } else {
                if (!SkipValue()) return false;
            }
            SkipWs();
            if (Peek() == ',') { ++pos_; continue; }
            if (Peek() == '}') { ++pos_; return true; }
            return false;
        }
        return false;
    }

private:
    std::string s_;
    size_t pos_ = 0;

    void SkipWs() {
        while (pos_ < s_.size() && (s_[pos_] == ' ' || s_[pos_] == '\t' || s_[pos_] == '\r' || s_[pos_] == '\n')) {
            ++pos_;
        }
    }
    char Peek() const { return pos_ < s_.size() ? s_[pos_] : '\0'; }
    bool Consume(char ch) {
        SkipWs();
        if (Peek() == ch) { ++pos_; return true; }
        return false;
    }

    bool ParseString(std::string& out) {
        SkipWs();
        if (Peek() != '"') return false;
        ++pos_;
        out.clear();
        while (pos_ < s_.size()) {
            char c = s_[pos_++];
            if (c == '"') return true;
            if (c == '\\' && pos_ < s_.size()) {
                char esc = s_[pos_++];
                out.push_back(esc);
            } else {
                out.push_back(c);
            }
        }
        return false;
    }

    bool ParseNumber(double& out) {
        SkipWs();
        size_t start = pos_;
        if (Peek() == '-') ++pos_;
        while (pos_ < s_.size() && (std::isdigit(static_cast<unsigned char>(s_[pos_])) || s_[pos_] == '.' ||
               s_[pos_] == 'e' || s_[pos_] == 'E' || s_[pos_] == '+' || s_[pos_] == '-')) {
            if ((s_[pos_] == '+' || s_[pos_] == '-') && s_[pos_ - 1] != 'e' && s_[pos_ - 1] != 'E') break;
            ++pos_;
        }
        if (pos_ == start) return false;
        out = std::strtod(s_.substr(start, pos_ - start).c_str(), nullptr);
        return true;
    }

    bool ParseBool(bool& out) {
        SkipWs();
        if (s_.compare(pos_, 4, "true") == 0) { pos_ += 4; out = true; return true; }
        if (s_.compare(pos_, 5, "false") == 0) { pos_ += 5; out = false; return true; }
        return false;
    }

    bool ParseVec3(Vector3& out) {
        if (!Consume('[')) return false;
        double x = 0, y = 0, z = 0;
        if (!ParseNumber(x) || !Consume(',') || !ParseNumber(y) || !Consume(',') || !ParseNumber(z) || !Consume(']')) {
            return false;
        }
        out = { static_cast<float>(x), static_cast<float>(y), static_cast<float>(z) };
        return true;
    }

    bool ParseFloatArray(std::vector<float>& out) {
        out.clear();
        if (!Consume('[')) return false;
        SkipWs();
        if (Peek() == ']') { ++pos_; return true; }
        while (pos_ < s_.size()) {
            double v = 0;
            if (!ParseNumber(v)) return false;
            out.push_back(static_cast<float>(v));
            SkipWs();
            if (Peek() == ',') { ++pos_; continue; }
            if (Peek() == ']') { ++pos_; return true; }
            return false;
        }
        return false;
    }

    bool ParseBoolArray(std::vector<bool>& out) {
        out.clear();
        if (!Consume('[')) return false;
        SkipWs();
        if (Peek() == ']') { ++pos_; return true; }
        while (pos_ < s_.size()) {
            bool b = false;
            if (!ParseBool(b)) return false;
            out.push_back(b);
            SkipWs();
            if (Peek() == ',') { ++pos_; continue; }
            if (Peek() == ']') { ++pos_; return true; }
            return false;
        }
        return false;
    }

    bool ParseVec3Array(std::vector<Vector3>& out) {
        out.clear();
        if (!Consume('[')) return false;
        SkipWs();
        if (Peek() == ']') { ++pos_; return true; }
        while (pos_ < s_.size()) {
            Vector3 v{};
            if (!ParseVec3(v)) return false;
            out.push_back(v);
            SkipWs();
            if (Peek() == ',') { ++pos_; continue; }
            if (Peek() == ']') { ++pos_; return true; }
            return false;
        }
        return false;
    }

    bool SkipValue() {
        SkipWs();
        char c = Peek();
        if (c == '"') { std::string tmp; return ParseString(tmp); }
        if (c == '{') {
            ++pos_;
            SkipWs();
            if (Peek() == '}') { ++pos_; return true; }
            while (pos_ < s_.size()) {
                std::string k;
                if (!ParseString(k) || !Consume(':') || !SkipValue()) return false;
                SkipWs();
                if (Peek() == ',') { ++pos_; continue; }
                if (Peek() == '}') { ++pos_; return true; }
                return false;
            }
            return false;
        }
        if (c == '[') {
            ++pos_;
            SkipWs();
            if (Peek() == ']') { ++pos_; return true; }
            while (pos_ < s_.size()) {
                if (!SkipValue()) return false;
                SkipWs();
                if (Peek() == ',') { ++pos_; continue; }
                if (Peek() == ']') { ++pos_; return true; }
                return false;
            }
            return false;
        }
        if (c == 't' || c == 'f') { bool b = false; return ParseBool(b); }
        if (s_.compare(pos_, 4, "null") == 0) { pos_ += 4; return true; }
        double num = 0;
        return ParseNumber(num);
    }
};

static bool LoadSweepJson(const fs::path& path, SweepData& out) {
    std::ifstream ifs(path);
    if (!ifs) return false;
    std::ostringstream oss;
    oss << ifs.rdbuf();
    JsonScanner sc(oss.str());
    return sc.ParseSweep(out);
}

struct StylePalette {
    Color buckets[6]; // 0:core, 1:primary, 2:mid, 3:dark_rim, 4:debris_lit, 5:smoke_lit
    bool litBucket[6];
    int ribbonThickVox;
    float trailWindowSec;
};

static StylePalette GetStylePalette(const std::string& style) {
    StylePalette sp{};
    sp.litBucket[0] = false;
    sp.litBucket[1] = false;
    sp.litBucket[2] = false;
    sp.litBucket[3] = false;
    sp.litBucket[4] = true;
    sp.litBucket[5] = true;

    if (style == "axe") {
        sp.buckets[0] = { 255, 250, 224, 255 }; // Incandescent white-gold
        sp.buckets[1] = { 255, 168,  42, 255 }; // Heavy amber
        sp.buckets[2] = { 224,  84,  28, 255 }; // Ember orange-red
        sp.buckets[3] = {  68,  28,  20, 255 }; // Dark umber rim
        sp.buckets[4] = { 104,  82,  62, 255 }; // Earth clod debris (lit)
        sp.buckets[5] = { 132, 118, 110, 255 }; // Dust smoke (lit)
        sp.ribbonThickVox = 5;
        sp.trailWindowSec = 0.115f;
    } else if (style == "mage") {
        sp.buckets[0] = { 242, 255, 255, 255 }; // Arcane white-cyan core
        sp.buckets[1] = {  92, 184, 255, 255 }; // Azure crystal
        sp.buckets[2] = {  68, 108, 236, 255 }; // Royal arcane blue
        sp.buckets[3] = {  28,  28,  78, 255 }; // Deep indigo rim
        sp.buckets[4] = { 128, 178, 240, 255 }; // Crystal shard (lit)
        sp.buckets[5] = { 172, 206, 246, 255 }; // Arcane mist (lit)
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.105f;
    } else { // sword
        sp.buckets[0] = { 245, 255, 255, 255 }; // White-hot cyan core
        sp.buckets[1] = {  76, 232, 255, 255 }; // Cyan primary
        sp.buckets[2] = {  34, 152, 235, 255 }; // Deep sky mid
        sp.buckets[3] = {  20,  48,  98, 255 }; // Dark navy rim
        sp.buckets[4] = { 150, 180, 210, 255 }; // Metal/stone spark
        sp.buckets[5] = { 180, 210, 236, 255 }; // Pale haze
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.095f;
    }
    return sp;
}

static Camera3D MakeOrthoCam(Vector3 target, float orthoSize, float yawDeg, float pitchDeg) {
    Camera3D cam{};
    float yaw = yawDeg * DEG2RAD;
    float pitch = pitchDeg * DEG2RAD;
    float dist = 30.0f;
    cam.target = target;
    cam.position = {
        target.x + dist * std::cos(pitch) * std::sin(yaw),
        target.y + dist * std::sin(pitch),
        target.z + dist * std::cos(pitch) * std::cos(yaw)
    };
    cam.up = { 0.0f, 1.0f, 0.0f };
    cam.fovy = orthoSize;
    cam.projection = CAMERA_ORTHOGRAPHIC;
    return cam;
}

static void PoseModelAtTime(Model& model, const ModelAnimation& anim, float tSec) {
    int frameCount = std::max(1, anim.frameCount);
    if (anim.boneCount <= 0 || anim.framePoses == nullptr || anim.bones == nullptr) return;
    constexpr float kBakeDt = 0.017f;
    float maxT = (frameCount - 1) * kBakeDt;
    float tEff = std::clamp(tSec, 0.0f, maxT);
    float fpos = tEff / kBakeDt;
    int f0 = std::clamp(static_cast<int>(std::floor(fpos + 1e-4f)), 0, frameCount - 1);
    int f1 = std::min(f0 + 1, frameCount - 1);
    float alpha = (f1 > f0) ? std::clamp(fpos - static_cast<float>(f0), 0.0f, 1.0f) : 0.0f;
    if (alpha < 1e-4f) alpha = 0.0f;
    std::vector<Transform> row(static_cast<size_t>(anim.boneCount));
    for (int b = 0; b < anim.boneCount; ++b) {
        const Transform& a = anim.framePoses[f0][b];
        const Transform& c = anim.framePoses[f1][b];
        if (alpha == 0.0f) { row[b] = a; continue; }
        row[b].translation = Vector3Lerp(a.translation, c.translation, alpha);
        row[b].rotation = QuaternionSlerp(a.rotation, c.rotation, alpha);
        row[b].scale = Vector3Lerp(a.scale, c.scale, alpha);
    }
    Transform* rows[1] = { row.data() };
    ModelAnimation tmp = anim;
    tmp.frameCount = 1;
    tmp.framePoses = rows;
    UpdateModelAnimationBones(model, tmp, 0);
}

struct ShaderSet {
    Shader lit{};
    Shader instStatic{};
    Shader outline{};

    int litUseSkinLoc = -1;
    int litEnableLitLoc = -1;
    int litCelLoc = -1;
    int litLightDirLoc = -1;
    int litPtPos0Loc = -1, litPtCol0Loc = -1, litPtPow0Loc = -1, litPtRad0Loc = -1;
    int litEnableShadowLoc = -1, litCaveMoodLoc = -1;

    int instEnableLitLoc = -1;
    int instCelLoc = -1;
    int instLightDirLoc = -1;
    int instEnableShadowLoc = -1, instCaveMoodLoc = -1;

    int outlineTexelLoc = -1;
    int outlineRadiusLoc = -1;
    int outlineColorLoc = -1;
    int outlineOnlyLoc = -1;

    bool Load(const fs::path& shaderDir) {
        std::string litVs = (shaderDir / "voxel_lit.vs").string();
        std::string litFs = (shaderDir / "voxel_lit.fs").string();
        std::string instVs = (shaderDir / "voxel_instanced_static.vs").string();
        std::string outFs = (shaderDir / "outline_post.fs").string();

        lit = LoadShader(litVs.c_str(), litFs.c_str());
        lit.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(lit, "mvp");
        lit.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocation(lit, "matModel");
        lit.locs[SHADER_LOC_VERTEX_BONEIDS] = GetShaderLocationAttrib(lit, "vertexBoneIds");
        lit.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] = GetShaderLocationAttrib(lit, "vertexBoneWeights");
        lit.locs[SHADER_LOC_BONE_MATRICES] = GetShaderLocation(lit, "boneMatrices");
        litUseSkinLoc = GetShaderLocation(lit, "useSkinning");
        litEnableLitLoc = GetShaderLocation(lit, "enableLighting");
        litCelLoc = GetShaderLocation(lit, "celShading");
        litLightDirLoc = GetShaderLocation(lit, "lightDir");
        litPtPos0Loc = GetShaderLocation(lit, "pointLightPos0");
        litPtCol0Loc = GetShaderLocation(lit, "pointLightColor0");
        litPtPow0Loc = GetShaderLocation(lit, "pointLightPower0");
        litPtRad0Loc = GetShaderLocation(lit, "pointLightRadius0");
        litEnableShadowLoc = GetShaderLocation(lit, "enableShadow");
        litCaveMoodLoc = GetShaderLocation(lit, "caveMood");

        instStatic = LoadShader(instVs.c_str(), litFs.c_str());
        instStatic.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(instStatic, "mvp");
        instStatic.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(instStatic, "instanceTransform");
        instEnableLitLoc = GetShaderLocation(instStatic, "enableLighting");
        instCelLoc = GetShaderLocation(instStatic, "celShading");
        instLightDirLoc = GetShaderLocation(instStatic, "lightDir");
        instEnableShadowLoc = GetShaderLocation(instStatic, "enableShadow");
        instCaveMoodLoc = GetShaderLocation(instStatic, "caveMood");

        outline = LoadShader(nullptr, outFs.c_str());
        outlineTexelLoc = GetShaderLocation(outline, "texelSize");
        outlineRadiusLoc = GetShaderLocation(outline, "outlineRadius");
        outlineColorLoc = GetShaderLocation(outline, "outlineColor");
        outlineOnlyLoc = GetShaderLocation(outline, "outlineOnly");

        if (!lit.id || !instStatic.id || !outline.id) return false;

        Vector3 lightDir = Vector3Normalize({ 0.43f, 0.76f, 0.49f });
        float ld[3] = { lightDir.x, lightDir.y, lightDir.z };
        int zero = 0, one = 1;

        SetShaderValue(lit, litEnableLitLoc, &one, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litCelLoc, &one, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litEnableShadowLoc, &zero, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litCaveMoodLoc, &zero, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litLightDirLoc, ld, SHADER_UNIFORM_VEC3);

        SetShaderValue(instStatic, instEnableLitLoc, &one, SHADER_UNIFORM_INT);
        SetShaderValue(instStatic, instCelLoc, &one, SHADER_UNIFORM_INT);
        SetShaderValue(instStatic, instEnableShadowLoc, &zero, SHADER_UNIFORM_INT);
        SetShaderValue(instStatic, instCaveMoodLoc, &zero, SHADER_UNIFORM_INT);
        SetShaderValue(instStatic, instLightDirLoc, ld, SHADER_UNIFORM_VEC3);

        float outCol[4] = { 18.0f / 255.0f, 10.0f / 255.0f, 22.0f / 255.0f, 1.0f };
        float outRad = 2.0f;
        SetShaderValue(outline, outlineColorLoc, outCol, SHADER_UNIFORM_VEC4);
        SetShaderValue(outline, outlineRadiusLoc, &outRad, SHADER_UNIFORM_FLOAT);
        SetShaderValue(outline, outlineOnlyLoc, &zero, SHADER_UNIFORM_INT);
        return true;
    }

    void SetPointLight0(Vector3 pos, Vector3 col, float power, float radius) const {
        float p[3] = { pos.x, pos.y, pos.z };
        float c[3] = { col.x, col.y, col.z };
        SetShaderValue(lit, litPtPos0Loc, p, SHADER_UNIFORM_VEC3);
        SetShaderValue(lit, litPtCol0Loc, c, SHADER_UNIFORM_VEC3);
        SetShaderValue(lit, litPtPow0Loc, &power, SHADER_UNIFORM_FLOAT);
        SetShaderValue(lit, litPtRad0Loc, &radius, SHADER_UNIFORM_FLOAT);
    }

    void Unload() const {
        if (lit.id) UnloadShader(lit);
        if (instStatic.id) UnloadShader(instStatic);
        if (outline.id) UnloadShader(outline);
    }
};

struct GroundGrid {
    Mesh cubeMesh{};
    Material mat{};
    PersistentInstanceBuffer bufA;
    PersistentInstanceBuffer bufB;

    void Init() {
        cubeMesh = GenMeshCube(1.0f, 1.0f, 1.0f);
        mat = LoadMaterialDefault();
        std::vector<float16> xA, xB;
        float step = 0.5f;
        int half = 8;
        Matrix sc = MatrixScale(step * 0.98f, 0.04f, step * 0.98f);
        for (int ix = -half; ix < half; ++ix) {
            for (int iz = -half; iz < half; ++iz) {
                Matrix m = MatrixMultiply(sc, MatrixTranslate((ix + 0.5f) * step, -0.02f, (iz + 0.5f) * step));
                if (((ix + iz) & 1) == 0) xA.push_back(MatrixToFloatV(m));
                else xB.push_back(MatrixToFloatV(m));
            }
        }
        bufA.UploadFloat16(xA, false);
        bufB.UploadFloat16(xB, false);
    }

    void Draw(ShaderSet& sh) {
        int off = 0;
        SetShaderValue(sh.instStatic, sh.instEnableLitLoc, &off, SHADER_UNIFORM_INT);
        InstancedDrawPass pass;
        pass.Begin(sh.instStatic);
        mat.maps[MATERIAL_MAP_DIFFUSE].color = { 44, 50, 62, 255 };
        pass.DrawMeshPersistent(cubeMesh, mat, bufA);
        mat.maps[MATERIAL_MAP_DIFFUSE].color = { 52, 59, 73, 255 };
        pass.DrawMeshPersistent(cubeMesh, mat, bufB);
        pass.End();
        int on = 1;
        SetShaderValue(sh.instStatic, sh.instEnableLitLoc, &on, SHADER_UNIFORM_INT);
    }

    void Unload() {
        bufA.Unload();
        bufB.Unload();
        UnloadMesh(cubeMesh);
        mat.shader.id = rlGetShaderIdDefault();
        UnloadMaterial(mat);
    }
};

struct VfxBuckets {
    std::vector<float16> matrices[6];
    Mesh cubeMesh{};
    Material cubeMat{};
    PersistentInstanceBuffer bufs[6];
    bool ready = false;

    void Init() {
        if (ready) return;
        cubeMesh = GenMeshCube(1.0f, 1.0f, 1.0f);
        cubeMat = LoadMaterialDefault();
        for (int i = 0; i < 6; ++i) bufs[i].Reserve(1024);
        ready = true;
    }

    void Clear() {
        for (int i = 0; i < 6; ++i) matrices[i].clear();
    }

    int TotalCubes() const {
        int n = 0;
        for (int i = 0; i < 6; ++i) n += static_cast<int>(matrices[i].size());
        return n;
    }

    void AddBox(int bucket, Vector3 center, Vector3 scale, Vector3 rotRad) {
        if (bucket < 0 || bucket >= 6) return;
        Matrix m = MatrixMultiply(
            MatrixMultiply(MatrixScale(scale.x, scale.y, scale.z), MatrixRotateXYZ(rotRad)),
            MatrixTranslate(center.x, center.y, center.z));
        matrices[bucket].push_back(MatrixToFloatV(m));
    }

    int Draw(ShaderSet& sh, const StylePalette& pal) {
        int drawCalls = 0;
        for (int i = 0; i < 6; ++i) {
            if (matrices[i].empty()) continue;
            int litVal = pal.litBucket[i] ? 1 : 0;
            SetShaderValue(sh.instStatic, sh.instEnableLitLoc, &litVal, SHADER_UNIFORM_INT);
            InstancedDrawPass pass;
            pass.Begin(sh.instStatic);
            bufs[i].UploadFloat16(matrices[i], true);
            cubeMat.maps[MATERIAL_MAP_DIFFUSE].color = pal.buckets[i];
            drawCalls += pass.DrawMeshPersistentCulled(cubeMesh, cubeMat, bufs[i], nullptr, 0x7Fu);
            pass.End();
        }
        int on = 1;
        SetShaderValue(sh.instStatic, sh.instEnableLitLoc, &on, SHADER_UNIFORM_INT);
        return drawCalls;
    }

    void Unload() {
        if (!ready) return;
        for (int i = 0; i < 6; ++i) bufs[i].Unload();
        UnloadMesh(cubeMesh);
        cubeMat.shader.id = rlGetShaderIdDefault();
        UnloadMaterial(cubeMat);
        ready = false;
    }
};

static inline int QuantCoord(float x) {
    return static_cast<int>(std::llround(x * 70.0f));
}

static inline float SnapAngle45(float rad) {
    constexpr float kStep = PI * 0.25f;
    return std::round(rad / kStep) * kStep;
}

static Vector3 SampleVec3At(const std::vector<float>& times, const std::vector<Vector3>& vals, float t) {
    if (vals.empty()) return {};
    if (t <= times.front() || vals.size() == 1) return vals.front();
    if (t >= times.back()) return vals.back();
    auto it = std::upper_bound(times.begin(), times.end(), t);
    size_t i1 = static_cast<size_t>(it - times.begin());
    size_t i0 = i1 - 1;
    float dt = std::max(1e-6f, times[i1] - times[i0]);
    float a = std::clamp((t - times[i0]) / dt, 0.0f, 1.0f);
    return Vector3Lerp(vals[i0], vals[i1], a);
}

// Smooth ribbon geometry for --quantize 0 comparison
struct SmoothRibbonMesh {
    std::vector<Vector3> basePts;
    std::vector<Vector3> tipPts;
    std::vector<float> ages; // 0=tail .. 1=head
};

static void DrawSmoothRibbon(const SmoothRibbonMesh& rib, const StylePalette& pal, int& drawCalls) {
    if (rib.tipPts.size() < 2) return;
    // Draw layered smooth triangle strips (outer midtone, inner primary, white core near tip)
    // using raylib's rlgl immediate triangles without voxel quantization.
    // Disable depth-mask writes between coplanar layers to avoid z-fighting while preserving depth-test vs character!
    rlDrawRenderBatchActive();
    rlDisableBackfaceCulling();
    rlDisableDepthMask();
    BeginBlendMode(BLEND_ALPHA);
    auto emitStrip = [&](float sStart, float sEnd, Color col, float alphaStart, float alphaEnd) {
        rlBegin(RL_TRIANGLES);
        for (size_t i = 0; i + 1 < rib.tipPts.size(); ++i) {
            float u0 = rib.ages[i];
            float u1 = rib.ages[i + 1];
            Vector3 p0a = Vector3Lerp(rib.basePts[i], rib.tipPts[i], sStart);
            Vector3 p0b = Vector3Lerp(rib.basePts[i], rib.tipPts[i], sEnd);
            Vector3 p1a = Vector3Lerp(rib.basePts[i + 1], rib.tipPts[i + 1], sStart);
            Vector3 p1b = Vector3Lerp(rib.basePts[i + 1], rib.tipPts[i + 1], sEnd);
            p0a = Vector3Lerp(p0b, p0a, 0.25f + 0.75f * u0);
            p1a = Vector3Lerp(p1b, p1a, 0.25f + 0.75f * u1);

            uint8_t a0 = static_cast<uint8_t>(std::clamp(alphaStart + (alphaEnd - alphaStart) * u0, 0.0f, 255.0f));
            uint8_t a1 = static_cast<uint8_t>(std::clamp(alphaStart + (alphaEnd - alphaStart) * u1, 0.0f, 255.0f));

            rlColor4ub(col.r, col.g, col.b, a0); rlVertex3f(p0a.x, p0a.y, p0a.z);
            rlColor4ub(col.r, col.g, col.b, a0); rlVertex3f(p0b.x, p0b.y, p0b.z);
            rlColor4ub(col.r, col.g, col.b, a1); rlVertex3f(p1b.x, p1b.y, p1b.z);

            rlColor4ub(col.r, col.g, col.b, a0); rlVertex3f(p0a.x, p0a.y, p0a.z);
            rlColor4ub(col.r, col.g, col.b, a1); rlVertex3f(p1b.x, p1b.y, p1b.z);
            rlColor4ub(col.r, col.g, col.b, a1); rlVertex3f(p1a.x, p1a.y, p1a.z);
        }
        rlEnd();
        rlDrawRenderBatchActive();
        ++drawCalls;
    };

    emitStrip(0.52f, 1.00f, pal.buckets[2], 70.0f, 200.0f);
    emitStrip(0.68f, 1.00f, pal.buckets[1], 110.0f, 240.0f);
    emitStrip(0.86f, 1.00f, pal.buckets[0], 150.0f, 255.0f);
    EndBlendMode();
    rlEnableDepthMask();
    rlEnableBackfaceCulling();
}

static void BuildQuantizedSlash(
    const SweepData& sw,
    float tNow,
    const StylePalette& pal,
    VfxBuckets& vfx)
{
    float tStart = std::max(0.0f, tNow - pal.trailWindowSec);
    // Collect active samples inside [tStart, tNow]
    std::vector<std::tuple<float, Vector3, Vector3>> samples;
    for (size_t i = 0; i < sw.times.size(); ++i) {
        if (sw.times[i] < tStart || sw.times[i] > tNow) continue;
        if (sw.activeGate[i] || sw.speed[i] >= 0.45f * sw.speedThreshold) {
            samples.emplace_back(sw.times[i], sw.base[i], sw.tip[i]);
        }
    }
    if (!samples.empty() && std::get<0>(samples.back()) < tNow - 1e-4f) {
        samples.emplace_back(tNow, SampleVec3At(sw.times, sw.base, tNow), SampleVec3At(sw.times, sw.tip, tNow));
    }
    if (samples.size() < 2) return;

    // Deduplicated 1/70m voxel grid map: (ix, iy, iz) -> bucket priority (smaller = brighter/higher priority)
    std::map<std::tuple<int, int, int>, int> grid;
    auto putCell = [&](int ix, int iy, int iz, int bucket) {
        auto key = std::make_tuple(ix, iy, iz);
        auto it = grid.find(key);
        if (it == grid.end() || bucket < it->second) {
            grid[key] = bucket;
        }
    };

    float tMin = std::get<0>(samples.front());
    float tSpan = std::max(1e-4f, std::get<0>(samples.back()) - tMin);
    int halfThick = pal.ribbonThickVox / 2;
    float maxSpan = (pal.ribbonThickVox >= 5) ? 0.46f : 0.36f;

    for (size_t i = 0; i + 1 < samples.size(); ++i) {
        float ta = std::get<0>(samples[i]);
        float tb = std::get<0>(samples[i + 1]);
        Vector3 ba = std::get<1>(samples[i]);
        Vector3 pa = std::get<2>(samples[i]);
        Vector3 bb = std::get<1>(samples[i + 1]);
        Vector3 pb = std::get<2>(samples[i + 1]);

        float stepDist = std::max(Vector3Distance(pa, pb), Vector3Distance(ba, bb));
        int nTime = std::max(1, static_cast<int>(std::ceil(stepDist / kVoxSize)));
        for (int kt = 0; kt <= nTime; ++kt) {
            float ft = static_cast<float>(kt) / static_cast<float>(nTime);
            float tCur = ta + (tb - ta) * ft;
            float u = std::clamp((tCur - tMin) / tSpan, 0.0f, 1.0f);
            Vector3 bCur = Vector3Lerp(ba, bb, ft);
            Vector3 pCur = Vector3Lerp(pa, pb, ft);

            float sMin = 0.90f - maxSpan * std::pow(u, 0.72f);
            float bladeLen = Vector3Distance(bCur, pCur);
            int nRad = std::max(2, static_cast<int>(std::ceil(bladeLen * (1.0f - sMin) / kVoxSize)));

            for (int kr = 0; kr <= nRad; ++kr) {
                float sNorm = static_cast<float>(kr) / static_cast<float>(nRad);
                float s = sMin + (1.0f - sMin) * sNorm;
                Vector3 pos = Vector3Lerp(bCur, pCur, s);
                int cx = QuantCoord(pos.x);
                int cy = QuantCoord(pos.y);
                int cz = QuantCoord(pos.z);

                int bucket = 2; // midtone
                if (u > 0.62f && sNorm > 0.62f) bucket = 0;      // incandescent white-hot leading tip
                else if (u > 0.28f && sNorm > 0.25f) bucket = 1; // vibrant primary crescent body
                else if (u < 0.14f || sNorm < 0.10f) bucket = 3; // dark inner/trailing rim

                int localHalf = (u > 0.55f && sNorm > 0.50f) ? halfThick : std::max(0, halfThick - 1);
                for (int dy = -localHalf; dy <= localHalf; ++dy) {
                    int bCell = (std::abs(dy) == localHalf && localHalf >= 2 && bucket > 0) ? std::min(3, bucket + 1) : bucket;
                    putCell(cx, cy + dy, cz, bCell);
                }
            }
        }
    }

    // Subtle 1-voxel dark rim only along the inner-bottom edge of midtone cells (never over bright core/primary)
    std::vector<std::tuple<int, int, int>> rimCells;
    for (const auto& kv : grid) {
        if (kv.second == 2) {
            int ix, iy, iz;
            std::tie(ix, iy, iz) = kv.first;
            auto below = std::make_tuple(ix, iy - 1, iz);
            if (grid.find(below) == grid.end()) {
                rimCells.push_back(below);
            }
        }
    }
    for (const auto& nb : rimCells) {
        putCell(std::get<0>(nb), std::get<1>(nb), std::get<2>(nb), 3);
    }

    Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
    }
}

static void BuildSmoothSlashData(const SweepData& sw, float tNow, const StylePalette& pal, SmoothRibbonMesh& out) {
    out.basePts.clear();
    out.tipPts.clear();
    out.ages.clear();
    float tStart = std::max(0.0f, tNow - pal.trailWindowSec);
    std::vector<float> ts;
    for (size_t i = 0; i < sw.times.size(); ++i) {
        if (sw.times[i] < tStart || sw.times[i] > tNow) continue;
        if (sw.activeGate[i] || sw.speed[i] >= 0.45f * sw.speedThreshold) {
            ts.push_back(sw.times[i]);
        }
    }
    if (ts.empty()) return;
    if (ts.back() < tNow - 1e-4f) ts.push_back(tNow);
    float t0 = ts.front();
    float span = std::max(1e-4f, ts.back() - t0);
    for (float t : ts) {
        out.basePts.push_back(SampleVec3At(sw.times, sw.base, t));
        out.tipPts.push_back(SampleVec3At(sw.times, sw.tip, t));
        out.ages.push_back(std::clamp((t - t0) / span, 0.0f, 1.0f));
    }
}

static void AddImpactHitstop(
    Vector3 hitPos,
    const std::string& style,
    bool quantize,
    uint32_t seed,
    VfxBuckets& vfx)
{
    Pcg32 rng(seed ^ 0x9E3779B9u);
    auto snapPos = [&](Vector3 p) -> Vector3 {
        if (!quantize) return p;
        return {
            QuantCoord(p.x) * kVoxSize,
            QuantCoord(p.y) * kVoxSize,
            QuantCoord(p.z) * kVoxSize
        };
    };
    auto snapSize = [&](float s) -> float {
        if (!quantize) return s;
        int k = std::max(1, static_cast<int>(std::llround(s / kVoxSize)));
        return k * kVoxSize;
    };
    auto snapRot = [&](Vector3 r) -> Vector3 {
        if (!quantize) return r;
        return { SnapAngle45(r.x), SnapAngle45(r.y), SnapAngle45(r.z) };
    };

    Vector3 hp = snapPos(hitPos);
    bool heavy = (style == "axe");

    // 1) White-hot impact flash core cubes at contact point
    float coreSz = snapSize(heavy ? 6 * kVoxSize : 4 * kVoxSize);
    vfx.AddBox(0, hp, { coreSz, coreSz, coreSz }, snapRot({ 0.0f, PI * 0.25f, 0.0f }));

    // 2) Ultra-thin X-cross slash ribbons (matching action_lab.h 0.042m = 3vox)
    float crossLen = snapSize(heavy ? 1.35f : 1.05f);
    float crossTh = snapSize(heavy ? 4 * kVoxSize : 3 * kVoxSize);
    float yaw = quantize ? SnapAngle45(rng.Range(-0.5f, 0.5f)) : rng.Range(0.0f, 6.28f);
    vfx.AddBox(0, hp, { crossLen, crossTh, crossTh }, snapRot({ 0.40f, yaw, 0.75f }));
    vfx.AddBox(1, hp, { crossLen * 0.88f, crossTh, crossTh }, snapRot({ -0.40f, yaw, -0.75f }));

    // 3) Quantized radial hit sparks
    int sparkCount = heavy ? 26 : 18;
    for (int k = 0; k < sparkCount; ++k) {
        float theta = rng.Range(0.0f, 2.0f * PI);
        float phi = rng.Range(-0.65f, 0.85f);
        float dist = rng.Range(0.14f, heavy ? 0.62f : 0.48f);
        Vector3 dir = {
            std::cos(phi) * std::cos(theta),
            std::sin(phi),
            std::cos(phi) * std::sin(theta)
        };
        Vector3 spPos = snapPos(Vector3Add(hp, Vector3Scale(dir, dist)));
        float sz = snapSize(rng.Range(1.5f * kVoxSize, (heavy ? 4.2f : 3.0f) * kVoxSize));
        int b = (k % 4 == 0) ? 0 : ((k % 3 == 0) ? 2 : 1);
        Vector3 rot = quantize ? Vector3{ 0.0f, SnapAngle45(theta), 0.0f }
                               : Vector3{ rng.Range(0, 6.28f), rng.Range(0, 6.28f), rng.Range(0, 6.28f) };
        vfx.AddBox(b, spPos, { sz * 1.5f, sz, sz }, rot);
    }

    // 4) Axe heavy: lit earth clod debris & ground shockwave fragments
    if (style == "axe") {
        for (int k = 0; k < 14; ++k) {
            float a = rng.Range(0.0f, 2.0f * PI);
            float rad = rng.Range(0.18f, 0.65f);
            float h = rng.Range(0.03f, 0.34f);
            Vector3 dp = snapPos({ hp.x + std::cos(a) * rad, h, hp.z + std::sin(a) * rad });
            float sz = snapSize(rng.Range(2.0f * kVoxSize, 4.0f * kVoxSize));
            vfx.AddBox(4, dp, { sz, sz, sz }, quantize ? Vector3{ 0, 0, 0 } : Vector3{ rng.Range(0,6.28f), rng.Range(0,6.28f), 0 });
        }
    }
}

static void BuildGuardSpark(Vector3 anchor, const StylePalette& pal, uint32_t seed, VfxBuckets& vfx) {
    Pcg32 rng(seed ^ 0x517cc1b7u);
    std::map<std::tuple<int, int, int>, int> grid;
    auto put = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    int ax = QuantCoord(anchor.x);
    int ay = QuantCoord(anchor.y);
    int az = QuantCoord(anchor.z);

    // Concentric quantized voxel shock rings in XY plane facing +Z
    auto stampRing = [&](int radVox, int zOff, int b) {
        int steps = std::max(16, radVox * 8);
        for (int i = 0; i < steps; ++i) {
            float ang = (2.0f * PI * i) / steps;
            int dx = static_cast<int>(std::llround(std::cos(ang) * radVox));
            int dy = static_cast<int>(std::llround(std::sin(ang) * radVox));
            put(ax + dx, ay + dy, az + zOff, b);
        }
    };

    stampRing(4, 1, 0);
    stampRing(9, 1, 1);
    stampRing(14, 0, 2);
    stampRing(15, 0, 3);

    // Cross flash at center
    for (int d = -6; d <= 6; ++d) {
        put(ax + d, ay, az + 2, 0);
        put(ax, ay + d, az + 2, 0);
    }

    Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
    }

    // Radial sparks flying outward in forward +Z hemisphere
    for (int k = 0; k < 22; ++k) {
        float ang = rng.Range(0.0f, 2.0f * PI);
        float r = rng.Range(0.14f, 0.44f);
        float zf = rng.Range(0.04f, 0.28f);
        Vector3 p = {
            QuantCoord(anchor.x + std::cos(ang) * r) * kVoxSize,
            QuantCoord(anchor.y + std::sin(ang) * r) * kVoxSize,
            QuantCoord(anchor.z + zf) * kVoxSize
        };
        float sz = ((k % 3 == 0) ? 2 : 3) * kVoxSize;
        int b = (k % 3 == 0) ? 0 : ((k % 2 == 0) ? 1 : 2);
        vfx.AddBox(b, p, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
    (void)pal;
}

static void BuildMageBarrier(Vector3 anchor, uint32_t seed, VfxBuckets& vfx) {
    (void)seed;
    std::map<std::tuple<int, int, int>, int> grid;
    auto put = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    int ax = QuantCoord(anchor.x);
    int ay = QuantCoord(anchor.y);
    int az = QuantCoord(anchor.z);

    // 1/70m quantized hexagonal lattice-wire barrier (see-through open interior!)
    constexpr int R = 26; // ~0.37m radius (approx 0.74m diameter hex shield)
    Vector2 hexVerts[6];
    for (int k = 0; k < 6; ++k) {
        float ang = (PI / 6.0f) + k * (PI / 3.0f);
        hexVerts[k] = { std::cos(ang) * R, std::sin(ang) * R };
    }

    auto drawLine = [&](Vector2 a, Vector2 b, int zOff, int bucket, int thick = 1) {
        int steps = std::max(4, static_cast<int>(std::ceil(Vector2Distance(a, b) * 1.5f)));
        for (int s = 0; s <= steps; ++s) {
            float t = static_cast<float>(s) / steps;
            int dx = static_cast<int>(std::llround(a.x + (b.x - a.x) * t));
            int dy = static_cast<int>(std::llround(a.y + (b.y - a.y) * t));
            put(ax + dx, ay + dy, az + zOff, bucket);
            if (thick > 1) {
                put(ax + dx + 1, ay + dy, az + zOff, bucket);
                put(ax + dx, ay + dy + 1, az + zOff, bucket);
            }
        }
    };

    // Outer hex frame + dark rim
    for (int k = 0; k < 6; ++k) {
        Vector2 a = hexVerts[k];
        Vector2 b = hexVerts[(k + 1) % 6];
        drawLine(a, b, 0, 2, 2);
        drawLine({ a.x * 1.06f, a.y * 1.06f }, { b.x * 1.06f, b.y * 1.06f }, 0, 3, 1);
        // Inner secondary hex ring
        drawLine({ a.x * 0.62f, a.y * 0.62f }, { b.x * 0.62f, b.y * 0.62f }, 1, 1, 1);
        // Sparse radial lattice spokes (leaves interior mostly open for char visibility!)
        drawLine({ a.x * 0.25f, a.y * 0.25f }, a, 0, 2, 1);
    }

    // Center hit ripple (illuminated impact diamond + concentric pulse)
    for (int k = 0; k < 6; ++k) {
        Vector2 a = { hexVerts[k].x * 0.28f, hexVerts[k].y * 0.28f };
        Vector2 b = { hexVerts[(k + 1) % 6].x * 0.28f, hexVerts[(k + 1) % 6].y * 0.28f };
        drawLine(a, b, 2, 0, 1);
    }
    for (int d = -4; d <= 4; ++d) {
        put(ax + d, ay, az + 2, 0);
        put(ax, ay + d, az + 2, 0);
    }

    // Corner arcane nodes
    for (int k = 0; k < 6; ++k) {
        int vx = ax + static_cast<int>(std::llround(hexVerts[k].x));
        int vy = ay + static_cast<int>(std::llround(hexVerts[k].y));
        put(vx, vy, az + 1, 0);
        put(vx + 1, vy, az + 1, 1);
        put(vx - 1, vy, az + 1, 1);
    }

    Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
    }
}

static bool IsOutlineInk(Color c) {
    return std::abs(static_cast<int>(c.r) - 18) <= 3 &&
           std::abs(static_cast<int>(c.g) - 10) <= 3 &&
           std::abs(static_cast<int>(c.b) - 22) <= 3;
}

static bool ColorsDiffer(Color a, Color b) {
    return std::abs(static_cast<int>(a.r) - static_cast<int>(b.r)) > 4 ||
           std::abs(static_cast<int>(a.g) - static_cast<int>(b.g)) > 4 ||
           std::abs(static_cast<int>(a.b) - static_cast<int>(b.b)) > 4;
}

static void DrawCharModel(const Model& model, ShaderSet& sh) {
    int useSkin = (model.boneCount > 0) ? 1 : 0;
    SetShaderValue(sh.lit, sh.litUseSkinLoc, &useSkin, SHADER_UNIFORM_INT);
    Matrix id = MatrixIdentity();
    for (int m = 0; m < model.meshCount; ++m) {
        Material mat = model.materials[model.meshMaterial[m]];
        mat.shader = sh.lit;
        DrawMesh(model.meshes[m], mat, id);
    }
}

} // namespace

int main(int argc, char** argv) {
    std::string glbPath;
    std::string sweepPath;
    int clipArg = -1;
    float frame24 = 10.0f;
    std::string mode = "slash";
    int quantize = 1;
    std::string passMode = "after";
    int hitstop = 0;
    std::string style = "sword";
    uint32_t seed = 42;
    float camYaw = -45.0f;
    float camPitch = 20.0f;
    std::string outPng;
    std::string metricsOut;

    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto next = [&]() -> std::string { return (i + 1 < argc) ? argv[++i] : ""; };
        if (a == "--glb") glbPath = next();
        else if (a == "--sweep") sweepPath = next();
        else if (a == "--clip") clipArg = std::atoi(next().c_str());
        else if (a == "--frame") frame24 = static_cast<float>(std::atof(next().c_str()));
        else if (a == "--mode") mode = next();
        else if (a == "--quantize") quantize = std::atoi(next().c_str());
        else if (a == "--pass") passMode = next();
        else if (a == "--hitstop") hitstop = std::atoi(next().c_str());
        else if (a == "--style") style = next();
        else if (a == "--seed") seed = static_cast<uint32_t>(std::strtoul(next().c_str(), nullptr, 10));
        else if (a == "--cam-yaw") camYaw = static_cast<float>(std::atof(next().c_str()));
        else if (a == "--cam-pitch") camPitch = static_cast<float>(std::atof(next().c_str()));
        else if (a == "--out") outPng = next();
        else if (a == "--metrics-out") metricsOut = next();
    }

    if (glbPath.empty() || sweepPath.empty() || outPng.empty()) {
        std::cerr << "Usage: vfx_poc0 --glb <path> --sweep <path> [--clip <idx>] [--frame <24fps>] "
                  << "[--mode slash|guard_spark|mage_barrier] [--quantize 1|0] [--pass after|before] "
                  << "[--hitstop 0|1] [--style sword|axe|mage] [--seed 42] [--cam-yaw -45] [--cam-pitch 20] "
                  << "--out <png> [--metrics-out <json>]\n";
        return 1;
    }

    SweepData sweep{};
    if (!LoadSweepJson(sweepPath, sweep)) {
        std::cerr << "[ERROR] Failed to load sweep json: " << sweepPath << "\n";
        return 2;
    }

    SetTraceLogLevel(LOG_WARNING);
    SetConfigFlags(FLAG_WINDOW_HIDDEN | FLAG_MSAA_4X_HINT);
    InitWindow(kWidth, kHeight, "combat_vfx_poc0");
    SetTargetFPS(60);

    fs::path exeDir = fs::path(argv[0]).parent_path();
    fs::path shaderDir = fs::exists(exeDir / "shaders") ? (exeDir / "shaders") : exeDir;
    ShaderSet shaders{};
    if (!shaders.Load(shaderDir)) {
        std::cerr << "[ERROR] Failed to load shaders from " << shaderDir.string() << "\n";
        CloseWindow();
        return 3;
    }

    Model model = LoadModel(glbPath.c_str());
    if (model.meshCount <= 0) {
        std::cerr << "[ERROR] Failed to load model: " << glbPath << "\n";
        shaders.Unload();
        CloseWindow();
        return 4;
    }
    for (int i = 0; i < model.materialCount; ++i) {
        Texture2D& tex = model.materials[i].maps[MATERIAL_MAP_DIFFUSE].texture;
        if (tex.id > 0) {
            SetTextureFilter(tex, TEXTURE_FILTER_POINT);
            SetTextureWrap(tex, TEXTURE_WRAP_CLAMP);
        }
    }

    int animCount = 0;
    ModelAnimation* anims = (model.boneCount > 0) ? LoadModelAnimations(glbPath.c_str(), &animCount) : nullptr;
    int clipIdx = (clipArg >= 0) ? clipArg : sweep.clipIndex;
    if (anims != nullptr && animCount > 0) {
        clipIdx = std::clamp(clipIdx, 0, animCount - 1);
        PoseModelAtTime(model, anims[clipIdx], frame24 / 24.0f);
    }

    GroundGrid ground{};
    ground.Init();
    VfxBuckets vfx{};
    vfx.Init();

    StylePalette pal = GetStylePalette(style);
    float tNow = frame24 / 24.0f;

    SmoothRibbonMesh smoothRib{};
    Vector3 hitPoint = SampleVec3At(sweep.times, sweep.tip, tNow);

    if (mode == "slash") {
        if (quantize != 0) {
            BuildQuantizedSlash(sweep, tNow, pal, vfx);
        } else {
            BuildSmoothSlashData(sweep, tNow, pal, smoothRib);
        }
        if (hitstop != 0) {
            AddImpactHitstop(hitPoint, style, quantize != 0, seed, vfx);
            Vector3 lc = { pal.buckets[1].r / 255.0f, pal.buckets[1].g / 255.0f, pal.buckets[1].b / 255.0f };
            shaders.SetPointLight0(hitPoint, lc, 2.2f, 2.4f);
        } else {
            shaders.SetPointLight0({ 0, 0, 0 }, { 0, 0, 0 }, 0.0f, 1.0f);
        }
    } else if (mode == "guard_spark") {
        BuildGuardSpark(sweep.guardAnchor, pal, seed, vfx);
        Vector3 lc = { pal.buckets[1].r / 255.0f, pal.buckets[1].g / 255.0f, pal.buckets[1].b / 255.0f };
        shaders.SetPointLight0(sweep.guardAnchor, lc, 1.6f, 2.0f);
    } else if (mode == "mage_barrier") {
        BuildMageBarrier(sweep.guardAnchor, seed, vfx);
        Vector3 lc = { pal.buckets[1].r / 255.0f, pal.buckets[1].g / 255.0f, pal.buckets[1].b / 255.0f };
        shaders.SetPointLight0(sweep.guardAnchor, lc, 1.8f, 2.2f);
    }

    Camera3D cam = MakeOrthoCam({ 0.0f, 0.80f, 0.0f }, 2.60f, camYaw, camPitch);
    RenderTexture2D charRt = LoadRenderTexture(kWidth, kHeight);
    RenderTexture2D captureRt = LoadRenderTexture(kWidth, kHeight);
    SetTextureFilter(charRt.texture, TEXTURE_FILTER_POINT);
    SetTextureFilter(captureRt.texture, TEXTURE_FILTER_POINT);

    auto drawVfx = [&](int& dc) {
        dc = 0;
        if (mode == "slash" && quantize == 0) {
            DrawSmoothRibbon(smoothRib, pal, dc);
        }
        dc += vfx.Draw(shaders, pal);
    };

    float texel[2] = { 1.0f / static_cast<float>(kWidth), 1.0f / static_cast<float>(kHeight) };
    SetShaderValue(shaders.outline, shaders.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
    Rectangle srcRec = { 0.0f, 0.0f, static_cast<float>(kWidth), -static_cast<float>(kHeight) };

    // 1) Reference VFX-OFF pass for exact pixel silhouette & ink diff measurement
    BeginTextureMode(charRt);
    ClearBackground({ 0, 0, 0, 0 });
    BeginMode3D(cam);
    DrawCharModel(model, shaders);
    EndMode3D();
    EndTextureMode();
    glFinish();
    Image charRefImg = LoadImageFromTexture(charRt.texture);
    ImageFlipVertical(&charRefImg);

    BeginTextureMode(captureRt);
    ClearBackground({ 34, 42, 58, 255 });
    BeginMode3D(cam);
    ground.Draw(shaders);
    EndMode3D();
    BeginShaderMode(shaders.outline);
    DrawTextureRec(charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
    EndShaderMode();
    EndTextureMode();
    glFinish();
    Image refImg = LoadImageFromTexture(captureRt.texture);
    ImageFlipVertical(&refImg);

    // 2) Target VFX pass (run 3 warmup + measure)
    int vfxDrawCalls = 0;
    auto runFrame = [&]() {
        if (passMode == "before") {
            BeginTextureMode(charRt);
            ClearBackground({ 0, 0, 0, 0 });
            BeginMode3D(cam);
            DrawCharModel(model, shaders);
            drawVfx(vfxDrawCalls);
            EndMode3D();
            EndTextureMode();

            BeginTextureMode(captureRt);
            ClearBackground({ 34, 42, 58, 255 });
            BeginMode3D(cam);
            ground.Draw(shaders);
            EndMode3D();
            BeginShaderMode(shaders.outline);
            DrawTextureRec(charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
            EndShaderMode();
            EndTextureMode();
        } else {
            BeginTextureMode(charRt);
            ClearBackground({ 0, 0, 0, 0 });
            BeginMode3D(cam);
            DrawCharModel(model, shaders);
            EndMode3D();
            EndTextureMode();

            BeginTextureMode(captureRt);
            ClearBackground({ 34, 42, 58, 255 });
            BeginMode3D(cam);
            ground.Draw(shaders);
            EndMode3D();
            BeginShaderMode(shaders.outline);
            DrawTextureRec(charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
            EndShaderMode();

            // Color-mask OFF depth pre-pass for character so post-outline VFX occludes properly without black ink dots
            BeginMode3D(cam);
            rlDrawRenderBatchActive();
            rlColorMask(false, false, false, false);
            DrawCharModel(model, shaders);
            rlDrawRenderBatchActive();
            rlColorMask(true, true, true, true);
            drawVfx(vfxDrawCalls);
            EndMode3D();
            EndTextureMode();
        }
        glFinish();
    };

    runFrame();
    auto t0 = std::chrono::steady_clock::now();
    runFrame();
    auto t1 = std::chrono::steady_clock::now();
    double frameMs = std::chrono::duration<double, std::milli>(t1 - t0).count();

    Image outImg = LoadImageFromTexture(captureRt.texture);
    ImageFlipVertical(&outImg);

    fs::path outPath(outPng);
    if (!outPath.parent_path().empty()) fs::create_directories(outPath.parent_path());
    ExportImage(outImg, outPng.c_str());

    // Pixel metrics
    Color* cPixels = LoadImageColors(charRefImg);
    Color* rPixels = LoadImageColors(refImg);
    Color* oPixels = LoadImageColors(outImg);
    const int totalPx = kWidth * kHeight;
    int charSilhouettePx = 0;
    int vfxOccludingCharPx = 0;
    int outlineInkDiffPx = 0;
    int spuriousVfxInkPx = 0;

    for (int i = 0; i < totalPx; ++i) {
        bool inChar = cPixels[i].a > 128;
        if (inChar) {
            ++charSilhouettePx;
            if (ColorsDiffer(oPixels[i], rPixels[i])) {
                ++vfxOccludingCharPx;
            }
        }
        bool inkRef = IsOutlineInk(rPixels[i]);
        bool inkOut = IsOutlineInk(oPixels[i]);
        if (inkRef != inkOut) {
            ++outlineInkDiffPx;
            if (!inkRef && inkOut) {
                ++spuriousVfxInkPx;
            }
        }
    }

    double charOcclusionRatio = static_cast<double>(vfxOccludingCharPx) / std::max(1, charSilhouettePx);
    int vfxCubeCount = vfx.TotalCubes();

    if (!metricsOut.empty()) {
        fs::path mp(metricsOut);
        if (!mp.parent_path().empty()) fs::create_directories(mp.parent_path());
        std::ofstream mf(mp);
        mf << std::fixed << std::setprecision(6);
        mf << "{\n";
        mf << "  \"vfx_draw_calls\": " << vfxDrawCalls << ",\n";
        mf << "  \"vfx_cube_count\": " << vfxCubeCount << ",\n";
        mf << "  \"frame_ms\": " << frameMs << ",\n";
        mf << "  \"pass_mode\": \"" << passMode << "\",\n";
        mf << "  \"quantized\": " << (quantize != 0 ? "true" : "false") << ",\n";
        mf << "  \"char_silhouette_px\": " << charSilhouettePx << ",\n";
        mf << "  \"vfx_occluding_char_px\": " << vfxOccludingCharPx << ",\n";
        mf << "  \"char_occlusion_ratio\": " << charOcclusionRatio << ",\n";
        mf << "  \"outline_ink_diff_px\": " << outlineInkDiffPx << ",\n";
        mf << "  \"spurious_vfx_ink_px\": " << spuriousVfxInkPx << "\n";
        mf << "}\n";
    }

    std::cout << "[VFX_POC0] out=" << outPath.filename().string()
              << " mode=" << mode << " pass=" << passMode << " q=" << quantize
              << " dc=" << vfxDrawCalls << " cubes=" << vfxCubeCount
              << " occ=" << charOcclusionRatio << " ink_diff=" << outlineInkDiffPx
              << " spurious_ink=" << spuriousVfxInkPx << " ms=" << frameMs << "\n";

    UnloadImageColors(cPixels);
    UnloadImageColors(rPixels);
    UnloadImageColors(oPixels);
    UnloadImage(charRefImg);
    UnloadImage(refImg);
    UnloadImage(outImg);
    UnloadRenderTexture(charRt);
    UnloadRenderTexture(captureRt);
    vfx.Unload();
    ground.Unload();
    if (anims && animCount > 0) UnloadModelAnimations(anims, animCount);
    UnloadModel(model);
    shaders.Unload();
    CloseWindow();
    return 0;
}
