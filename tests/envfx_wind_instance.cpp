// E5b-1: インスタンスごとの風（CPU 計算）の単体テスト用ドライバー。Python（tests/test_envfx_e5b1.py）が出力を参照実装と比べる。
//   envfx_wind_instance gust               : 突風（B チャンネル）の 65536 バイトを出力
//   envfx_wind_instance instance <cases>    : 1 行 = 1 ケースの入力から ComputeInstanceWind の結果（値 4 つ + footprint）を出力
#include "envfx_magma_noise.h"
#include "envfx_wind.h"

#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>

// 行列と風データの対応: カリング・影のカリング・並べ替えの後でも、同じ添字の行列と風データが同じ木を指す。
// 各木の位置から決まる印（PositionTag）を風データにも埋め込んであるので、詰め直した後に行列の位置から作った印と一致するかを調べる。
static float16 PackedAt(float x, float y, float z, float scale) {
    float16 m{};
    m.v[0] = m.v[5] = m.v[10] = scale;
    m.v[15] = 1.0f;
    m.v[12] = x; m.v[13] = y; m.v[14] = z;
    return m;
}

static int RunMapping(const std::vector<unsigned char>& gustBytes) {
    using namespace envfx;
    const GustField gust{gustBytes.data(), 256};
    Camera3D cam{};
    cam.position = {10, 30, 10};
    cam.fovy = 16.0f;
    cam.projection = CAMERA_ORTHOGRAPHIC;
    WindFrame frame;
    frame.Set(cam, 720.0f, 3.7, 4.0f, 25.0f, 1.0f);
    const std::array<float, 4> shape{0.25f, 0.14f, 19.0f, 24.0f};
    std::vector<float16> packed;
    for (int i = 0; i < 40; ++i)
        for (int j = 0; j < 25; ++j)
            packed.push_back(PackedAt(0.91f * i + 0.13f * j, 0.0f, 1.07f * j + 0.07f * i, 0.8f + 0.01f * ((i * 7 + j * 3) % 40)));
    InstanceWindSet set;
    set.Resize(packed.size());
    const auto compute = [&](std::size_t k) {
        const auto& m = packed[k];
        return ComputeInstanceWind(frame, shape, m.v[12], m.v[13], m.v[14], m.v[5], gust).value;
    };
    int failures = 0, checked = 0;
    const auto verify = [&](const char* name, const std::vector<int>& idx, const std::vector<std::array<float, 4>>& out) {
        if (out.size() != idx.size()) { ++failures; std::fprintf(stderr, "%s: size\n", name); return; }
        for (std::size_t i = 0; i < idx.size(); ++i) {
            const auto& m = packed[std::size_t(idx[i])];   // このスロットに詰めた行列
            const auto expected = ComputeInstanceWind(frame, shape, m.v[12], m.v[13], m.v[14], m.v[5], gust).value;
            ++checked;
            if (out[i][3] != PositionTag(m.v[12], m.v[14]) || out[i] != expected) {
                if (++failures < 5) std::fprintf(stderr, "%s: slot %zu tree %d mismatch\n", name, i, idx[i]);
            }
        }
    };
    const auto select = [&](auto&& keep) {
        std::vector<int> idx;
        for (int k = 0; k < int(packed.size()); ++k) if (keep(packed[std::size_t(k)])) idx.push_back(k);
        return idx;
    };
    std::vector<std::array<float, 4>> out;
    set.NewFrame();
    // 本描画: 視錐台で間引く（一部）。
    const auto main_idx = select([](const float16& m) { return m.v[12] > 8.0f && m.v[12] < 27.0f; });
    set.Gather(main_idx, out, compute);
    verify("main", main_idx, out);
    // 影: 光の箱 + 影のカリングで別の部分集合（主描画と重なる木と、影だけの木がある）。
    const auto shadow_idx = select([](const float16& m) { return m.v[12] > 3.0f && m.v[12] < 20.0f && (int(m.v[14]) % 3 != 0); });
    set.Gather(shadow_idx, out, compute);
    verify("shadow", shadow_idx, out);
    // 輪郭（legacy）: 全順序。
    std::vector<int> all(packed.size());
    for (std::size_t k = 0; k < all.size(); ++k) all[k] = int(k);
    set.GatherAll(out, compute);
    verify("full", all, out);
    // 同じフレームでは、本描画と影が重なる木を再計算しない。
    const std::size_t afterFirstFrame = set.computed;
    if (afterFirstFrame != packed.size()) { ++failures; std::fprintf(stderr, "cache: computed %zu != %zu\n", afterFirstFrame, packed.size()); }
    // 並べ替えた添字の並び（面バケットや距離順の並べ替えを想定）でも対応は崩れない。
    auto shuffled = main_idx;
    for (std::size_t i = 0; i < shuffled.size(); ++i) std::swap(shuffled[i], shuffled[(i * 7 + 3) % shuffled.size()]);
    set.Gather(shuffled, out, compute);
    verify("shuffled", shuffled, out);
    // 空の選択。
    set.Gather({}, out, compute);
    if (!out.empty()) ++failures;
    // 次のフレームは再計算する。
    set.NewFrame();
    set.Gather(main_idx, out, compute);
    if (set.computed != main_idx.size()) { ++failures; std::fprintf(stderr, "new frame did not recompute\n"); }
    verify("next", main_idx, out);
    {   // 方式の指定（--wind-impl / --bench-wind-impl-ab）
        WindImpl a = WindImpl::W4, b = WindImpl::W4;
        if (!ParseWindImpl("w1", a) || a != WindImpl::W1 || ParseWindImpl("w5", a) || ParseWindImpl("", a) || a != WindImpl::W1) ++failures;
        if (!ParseWindImplPair("off,w4", a, b) || a != WindImpl::Off || b != WindImpl::W4) ++failures;
        if (ParseWindImplPair("w1", a, b) || ParseWindImplPair("w1,w2,w3", a, b) || ParseWindImplPair("w1,x", a, b) || a != WindImpl::Off) ++failures;
        if (std::string(WindImplName(WindImpl::W3)) != "w3" || std::string(WindImplName(WindImpl::Off)) != "off") ++failures;
    }
    if (!WindAttributeSupported(16) || WindAttributeSupported(15) || !WindAttributeSupported(32)) ++failures;
    std::printf("checked=%d failures=%d\n", checked, failures);
    return failures ? 1 : 0;
}

int main(int argc, char** argv) {
    if (argc < 2) return 2;
    std::array<int, 256> cdf;
    const auto pixels = envfx::MagmaNoise::Generate(cdf);
    std::vector<unsigned char> gustBytes(size_t(256) * 256);
    for (size_t i = 0; i < gustBytes.size(); ++i) gustBytes[i] = pixels[i * 4 + 2];
    if (!std::strcmp(argv[1], "gust")) {
        for (const auto b : gustBytes) std::printf("%d\n", int(b));
        return 0;
    }
    if (!std::strcmp(argv[1], "instance") && argc >= 3) {
        std::ifstream file(argv[2]);
        std::string line;
        const envfx::GustField gust{gustBytes.data(), 256};
        while (std::getline(file, line)) {
            std::istringstream in(line);
            float ox, oy, oz, scale, speed, yaw, time, quality, perspective, ex, ey, ez, height, fovy, rigidity, seed, density;
            if (!(in >> ox >> oy >> oz >> scale >> speed >> yaw >> time >> quality >> perspective >> ex >> ey >> ez >> height >> fovy
                  >> rigidity >> seed >> density)) return 3;
            Camera3D cam{};
            cam.position = {ex, ey, ez};
            cam.fovy = fovy;
            cam.projection = perspective > 0.5f ? CAMERA_PERSPECTIVE : CAMERA_ORTHOGRAPHIC;
            envfx::WindFrame frame;
            frame.Set(cam, height, double(time), speed, yaw, quality);
            const auto result = envfx::ComputeInstanceWind(frame, {rigidity, 0.14f, seed, density}, ox, oy, oz, scale, gust);
            std::printf("%.9g %.9g %.9g %.9g %.9g\n", result.value[0], result.value[1], result.value[2], result.value[3], result.footprint);
        }
        return 0;
    }
    if (!std::strcmp(argv[1], "mapping")) return RunMapping(gustBytes);
    return 2;
}
