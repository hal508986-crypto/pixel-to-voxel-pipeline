// E5b-1: 実際の GLSL（viewer/shaders/envfx_foliage.glsl）の風の数値を取り出すテスト用ドライバー（製品の描画経路ではない）。
//
// 非表示ウィンドウの GL コンテキストで、頂点シェーダーと同じ関数 foliageDeform を含むフラグメントシェーダーを動かし、
// float32 のテクスチャへ「ワールド位置の変位」と「法線の変位」を書き出して標準出力へ出す。
//   W1 = E5a（頂点ごとに突風テクスチャを読む。実際の GL_LINEAR の補間）
//   W4 = E5b-1（CPU が計算したインスタンスごとの vec4 を渡す。C++ の ComputeInstanceWind をここで呼ぶ）
// Python（tests/test_envfx_e5b1.py）が、同じ入力から Python 参照実装の値を作って比べる。
//
// 入力（--cases <file>）: 先頭行に "<シナリオ数>"。各シナリオ: 1 行目にフレーム・樹種のパラメータ、続けて "<頂点数>" と頂点行。
// 出力: 頂点ごとに  w1:  dx dy dz ndx ndy ndz  w4: dx dy dz ndx ndy ndz  iw: 4 値

#include "envfx_magma_noise.h"
#include "envfx_wind.h"
#include "rlgl.h"

#include <array>
#include <cstdio>
#include <filesystem>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

namespace fs = std::filesystem;

static std::string ReadFile(const fs::path& path) {
    std::ifstream file(path, std::ios::binary);
    return std::string(std::istreambuf_iterator<char>(file), {});
}

// envfx::FoliageShader::Load と同じ組み立て（#version の次の行へ定義と共通 GLSL を挿入）。
static std::string Compose(const std::string& common, int impl, bool low, const std::string& body) {
    std::string out = "#version 330\n#define ENVFX_FOLIAGE 1\n#define ENVFX_WIND_IMPL " + std::to_string(impl) + "\n";
    if (low) out += "#define ENVFX_FOLIAGE_CROWN 1\n";
    return out + common + "\n" + body;
}

static const char* kVertex = R"(#version 330
layout(location = 0) in vec3 vertexPosition;
layout(location = 1) in vec2 vertexTexCoord;
uniform mat4 mvp;
void main() { gl_Position = mvp * vec4(vertexPosition, 1.0); }
)";

// 1 画素 = 1 頂点の 1 要素（y = 0: ワールド位置の変位、y = 1: 法線の変位）。入力は 4 行（texelFetch）。
static const char* kFragment = R"(
uniform sampler2D inputs;
out vec4 finalColor;
void main()
{
    int i = int(gl_FragCoord.x);
    vec4 a = texelFetch(inputs, ivec2(i, 0), 0);   // local.xyz, leaf.x
    vec4 b = texelFetch(inputs, ivec2(i, 1), 0);   // leaf.y(weight), origin.xyz
    vec4 c = texelFetch(inputs, ivec2(i, 2), 0);   // yaw cos, yaw sin, scale, 0
    vec4 w = texelFetch(inputs, ivec2(i, 3), 0);   // 風（W4 のみ）
    float s = c.z;
    mat4 model = mat4(vec4(s * c.x, 0.0, -s * c.y, 0.0), vec4(0.0, s, 0.0, 0.0),
                      vec4(s * c.y, 0.0, s * c.x, 0.0), vec4(b.yzw, 1.0));
    vec3 local = a.xyz;
    vec3 world = (model * vec4(local, 1.0)).xyz;
    vec3 normal = normalize(mat3(model) * normalize(vec3(0.3, 0.8, 0.5) + local));
    vec3 world0 = world, normal0 = normal;
    foliageDeform(model, local, vec2(a.w, b.x), w, world, normal);
    finalColor = gl_FragCoord.y < 1.0 ? vec4(world - world0, 1.0) : vec4(normal - normal0, 1.0);
}
)";

struct FloatTarget {
    unsigned fbo = 0, tex = 0;
    int width = 0, height = 0;
    bool Create(int w, int h) {
        width = w; height = h;
        fbo = rlLoadFramebuffer();
        tex = rlLoadTexture(nullptr, w, h, RL_PIXELFORMAT_UNCOMPRESSED_R32G32B32A32, 1);
        if (!fbo || !tex) return false;
        rlFramebufferAttach(fbo, tex, RL_ATTACHMENT_COLOR_CHANNEL0, RL_ATTACHMENT_TEXTURE2D, 0);
        return rlFramebufferComplete(fbo);
    }
    RenderTexture2D Render() const { return RenderTexture2D{fbo, Texture{tex, width, height, 1, RL_PIXELFORMAT_UNCOMPRESSED_R32G32B32A32}, Texture{}}; }
};

struct Scenario {
    envfx::WindFrame frame;
    std::array<float, 4> fix{}, shape{};
    Vector3 crown{};
    std::array<Vector3, 6> pivots{};
    float quality = 1;
    struct Vertex { float local[3], leaf, weight, origin[3], yaw, scale; };
    std::vector<Vertex> vertices;
};

static bool ReadScenarios(const char* path, std::vector<Scenario>& out) {
    std::ifstream file(path);
    int count = 0;
    if (!(file >> count)) return false;
    for (int s = 0; s < count; ++s) {
        Scenario sc;
        float ex, ey, ez, height, fovy, perspective, speed, yawDeg, time, quality;
        if (!(file >> ex >> ey >> ez >> height >> fovy >> perspective >> speed >> yawDeg >> time >> quality)) return false;
        for (auto& v : sc.fix) file >> v;
        for (auto& v : sc.shape) file >> v;
        file >> sc.crown.x >> sc.crown.y >> sc.crown.z;
        for (auto& p : sc.pivots) file >> p.x >> p.y >> p.z;
        Camera3D cam{};
        cam.position = {ex, ey, ez};
        cam.fovy = fovy;
        cam.projection = perspective > 0.5f ? CAMERA_PERSPECTIVE : CAMERA_ORTHOGRAPHIC;
        sc.frame.Set(cam, height, double(time), speed, yawDeg, quality);
        sc.quality = quality;
        int n = 0;
        file >> n;
        for (int i = 0; i < n; ++i) {
            Scenario::Vertex v;
            if (!(file >> v.local[0] >> v.local[1] >> v.local[2] >> v.leaf >> v.weight >> v.origin[0] >> v.origin[1] >> v.origin[2] >> v.yaw >> v.scale))
                return false;
            sc.vertices.push_back(v);
        }
        out.push_back(std::move(sc));
    }
    return true;
}

int main(int argc, char** argv) {
    if (argc < 4 || std::strcmp(argv[1], "--cases") != 0) {
        std::fprintf(stderr, "usage: wind_gl_test --cases <file> <shader dir>\n");
        return 2;
    }
    std::vector<Scenario> scenarios;
    if (!ReadScenarios(argv[2], scenarios)) { std::fprintf(stderr, "bad cases file\n"); return 2; }
    const fs::path shaderDir = argv[3];
    SetTraceLogLevel(LOG_WARNING);
    SetConfigFlags(FLAG_WINDOW_HIDDEN);
    InitWindow(64, 64, "wind_gl_test");
    envfx::MagmaNoise noise;
    if (!noise.Load()) { std::fprintf(stderr, "noise load failed\n"); return 3; }
    SetTextureFilter(noise.texture, TEXTURE_FILTER_BILINEAR);   // E5a は glBindSampler で LINEAR を使う（同じ補間）
    SetTextureWrap(noise.texture, TEXTURE_WRAP_REPEAT);
    const envfx::GustField gust{noise.gustBytes.data(), 256};
    const std::string common = ReadFile(shaderDir / "envfx_foliage.glsl");
    if (common.empty()) { std::fprintf(stderr, "envfx_foliage.glsl not found\n"); return 3; }

    for (size_t si = 0; si < scenarios.size(); ++si) {
        const auto& sc = scenarios[si];
        const int n = int(sc.vertices.size());
        FloatTarget target;
        if (!target.Create(n, 2)) { std::fprintf(stderr, "float target failed\n"); return 3; }
        std::vector<std::array<float, 4>> instanceWind(static_cast<size_t>(n), std::array<float, 4>{});
        std::vector<float> in(size_t(n) * 4 * 4);
        for (int i = 0; i < n; ++i) {
            const auto& v = sc.vertices[size_t(i)];
            const auto iw = envfx::ComputeInstanceWind(sc.frame, sc.shape, v.origin[0], v.origin[1], v.origin[2], v.scale, gust);
            instanceWind[size_t(i)] = iw.value;
            const float yaw = v.yaw * DEG2RAD;
            const float rows[4][4] = {{v.local[0], v.local[1], v.local[2], v.leaf},
                                      {v.weight, v.origin[0], v.origin[1], v.origin[2]},
                                      {std::cos(yaw), std::sin(yaw), v.scale, 0.0f},
                                      {iw.value[0], iw.value[1], iw.value[2], iw.value[3]}};
            for (int r = 0; r < 4; ++r) std::memcpy(&in[(size_t(r) * n + size_t(i)) * 4], rows[r], sizeof(rows[r]));
        }
        const unsigned inputTex = rlLoadTexture(in.data(), n, 4, RL_PIXELFORMAT_UNCOMPRESSED_R32G32B32A32, 1);
        std::array<std::vector<float>, 2> result;   // [0] = W1, [1] = W4
        for (int variant = 0; variant < 2; ++variant) {
            const int impl = variant == 0 ? 1 : 4;
            const bool low = sc.quality == 0.0f;
            const std::string fragment = Compose(common, impl, low, kFragment);
            Shader shader = LoadShaderFromMemory(kVertex, fragment.c_str());
            if (shader.id == rlGetShaderIdDefault()) { std::fprintf(stderr, "shader compile failed (impl %d)\n", impl); return 3; }
            const auto loc = [&](const char* name) { return GetShaderLocation(shader, name); };
            BeginTextureMode(target.Render());
            ClearBackground(BLANK);
            rlDisableColorBlend();
            BeginShaderMode(shader);
            const auto setv = [&](const char* name, const float* data, int type, int count = 1) {
                const int l = loc(name);
                if (l >= 0) SetShaderValueV(shader, l, data, type, count);
            };
            setv("windMotion", sc.frame.motion.data(), SHADER_UNIFORM_VEC4);
            setv("windTravel", sc.frame.travel.data(), SHADER_UNIFORM_VEC2);
            setv("windEye", sc.frame.eye.data(), SHADER_UNIFORM_VEC4);
            setv("windLod", sc.frame.lod.data(), SHADER_UNIFORM_VEC4);
            setv("foliageFix", sc.fix.data(), SHADER_UNIFORM_VEC4);
            setv("foliageShape", sc.shape.data(), SHADER_UNIFORM_VEC4);
            setv("foliageCrown", &sc.crown.x, SHADER_UNIFORM_VEC3);
            setv("foliagePivots[0]", &sc.pivots[0].x, SHADER_UNIFORM_VEC3, 6);
            // バッチ描画のテクスチャは SetShaderValueTexture（rlSetUniformSampler）で渡す。直接 rlEnableTexture するとバッチの描画先画像に上書きされる。
            SetShaderValueTexture(shader, loc("inputs"), Texture2D{inputTex, n, 4, 1, RL_PIXELFORMAT_UNCOMPRESSED_R32G32B32A32});
            if (impl == 1) SetShaderValueTexture(shader, loc("foliageNoise"), noise.texture);
            DrawRectangle(0, 0, n, 2, WHITE);
            rlDrawRenderBatchActive();
            EndShaderMode();

            EndTextureMode();
            auto* pixels = static_cast<float*>(rlReadTexturePixels(target.tex, n, 2, RL_PIXELFORMAT_UNCOMPRESSED_R32G32B32A32));
            result[size_t(variant)].assign(pixels, pixels + size_t(n) * 2 * 4);
            RL_FREE(pixels);
            UnloadShader(shader);
        }
        for (int i = 0; i < n; ++i) {
            const auto row = [&](int variant, int y) { return &result[size_t(variant)][(size_t(y) * n + size_t(i)) * 4]; };
            const auto* iw = &instanceWind[size_t(i)];
            std::printf("%zu w1 %.9g %.9g %.9g %.9g %.9g %.9g w4 %.9g %.9g %.9g %.9g %.9g %.9g iw %.9g %.9g %.9g %.9g\n", si,
                        row(0, 0)[0], row(0, 0)[1], row(0, 0)[2], row(0, 1)[0], row(0, 1)[1], row(0, 1)[2],
                        row(1, 0)[0], row(1, 0)[1], row(1, 0)[2], row(1, 1)[0], row(1, 1)[1], row(1, 1)[2],
                        (*iw)[0], (*iw)[1], (*iw)[2], (*iw)[3]);
        }
        rlUnloadTexture(inputTex);
        rlUnloadTexture(target.tex);
        rlUnloadFramebuffer(target.fbo);
    }
    CloseWindow();
    return 0;
}
