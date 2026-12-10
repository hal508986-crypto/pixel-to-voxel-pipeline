#pragma once
// E5b-1: 木の風を CPU で「インスタンスごとに 1 回」計算し、頂点属性（location 14、divisor 1）で渡すための純ロジック。
// GL にも raylib のリンクにも依存しない（型とマクロだけを使う）。単体テスト: tests/envfx_wind_instance.cpp、viewer/tests/wind_gl_test.cpp。
//
// E5a は同じ式を頂点シェーダーが頂点ごとに（突風のテクスチャ参照を含めて）評価していた。ここではインスタンスごとに一定の項
// （遠景の減衰・突風・位相の基準・detail の係数）だけを CPU へ移す。式と定数は envfx_foliage.glsl / scripts/envfx_foliage.py と同じ。

#include "raylib.h"
#include "raymath.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <string_view>
#include <vector>

namespace envfx {

// 風のフレーム状態（E5a から移設。GLSL の uniform へそのまま渡す float 値）。CPU の風計算も同じ値を入力にする。
struct WindFrame {
    static constexpr float Near = 0.73f, Far = 0.99f, DetailFar = 0.95f;
    static constexpr float LowNear = 0.77f, LowFar = 1.02f;
    std::array<float, 4> motion{}, eye{}, lod{};
    std::array<float, 2> travel{};

    void Set(const Camera3D& cam, float height, double time, float speed, float yaw, float quality,
             bool integrated = false, double integratedTime = 0) {
        const auto angle = yaw * DEG2RAD;
        const float x = std::cos(angle), z = std::sin(angle);
        const double windTime = integrated ? integratedTime : time * (0.8 + 0.4 * (speed / 8.0));
        const auto drift = [windTime](double velocity) {
            return velocity == 0 ? 0.0f : float(std::fmod(windTime, 16.0 / std::abs(velocity)) * velocity);
        };
        constexpr double advection = 2.0 * PI / (3.8 * 0.64);
        travel = {drift(advection*x), drift(advection*z)};
        motion = {x, z, speed / 8.0f, float(std::fmod(windTime, 3.8) * (2.0 * PI / 3.8))};
        const bool perspective = cam.projection == CAMERA_PERSPECTIVE;
        eye = {cam.position.x, cam.position.y, cam.position.z,
               perspective ? 2.0f * std::tan(0.5f * cam.fovy * DEG2RAD) / height : 0.0f};
        const bool low = quality == 0.0f;
        lod = {perspective ? 0.0f : cam.fovy / height, std::min(1.0f, quality),
               low ? LowNear : Near, low ? LowFar : Far};
    }

    // P は shape（剛性・最大変位・樹種 seed・ボクセル密度）と count を持つ型（FoliageParams）。
    template<class P> bool Active(const P& shape, float maxScale) const {
        return motion[2] > 0 && shape.count > 0 && lod[0] * shape.shape[3] < lod[3] * maxScale;
    }
    template<class P> bool Detailed(const P& shape, float maxScale) const {
        return lod[1] > 0 && lod[0] * shape.shape[3] < DetailFar * maxScale;
    }
};

// 突風テクスチャ（256×256 の B チャンネル）の CPU 側の写し。GL の GL_LINEAR + GL_REPEAT と同じ双線形補間（テクセル中心 = +0.5）。
// GL の補間重みは固定小数点（8 bit 程度）なので、ここは浮動小数点の厳密値。差は変位にして 1e-4 m 程度。
struct GustField {
    const unsigned char* bytes = nullptr;
    int size = 256;

    float Sample(float u, float v) const {
        const float x = u * float(size) - 0.5f, y = v * float(size) - 0.5f;
        const float fx = std::floor(x), fy = std::floor(y);
        const float tx = x - fx, ty = y - fy;
        const int mask = size - 1;
        const int i = int(fx) & mask, j = int(fy) & mask, i1 = (i + 1) & mask, j1 = (j + 1) & mask;
        const auto texel = [&](int a, int b) { return float(bytes[size_t(b) * size + a]) * (1.0f / 255.0f); };
        const float low = texel(i, j) + tx * (texel(i1, j) - texel(i, j));
        const float high = texel(i, j1) + tx * (texel(i1, j1) - texel(i, j1));
        return low + ty * (high - low);
    }
};

inline float Smooth01(float lo, float hi, float x) {
    const float t = std::clamp((x - lo) / (hi - lo), 0.0f, 1.0f);
    return t * t * (3.0f - 2.0f * t);
}

inline float FractPart(float x) { return x - std::floor(x); }

// 行列と風データの対応を調べる印（位置から決まる。描画には使わない）。
inline float PositionTag(float x, float z) { return FractPart(x * 0.1031f + z * 0.11369f); }

// インスタンスごとの風（vec4）: {位相の基準, 駆動の基準振幅, detail の係数, 位置の印}
// 駆動の基準振幅 = 遠景の減衰 × 風の強さ × (1 − 剛性) × (0.43 + 0.57 × 突風)。0 のとき頂点側は何も動かさない。
// detail の係数は 品質 > 0 かつ footprint < 0.95 のときだけ 1 − smoothstep(0.55, 0.95, footprint)（頂点の重みを掛けて使う）。
struct InstanceWindResult {
    std::array<float, 4> value{};
    float footprint = 0.0f;   // 診断用（描画には渡さない）
};

// shape = {剛性, 最大変位 m, 樹種 seed, ボクセル密度}。origin は配置行列の平行移動（m12, m13, m14）、scale は m5。
inline InstanceWindResult ComputeInstanceWind(const WindFrame& frame, const std::array<float, 4>& shape,
                                              float ox, float oy, float oz, float scale, const GustField& gust) {
    InstanceWindResult result;
    auto& w = result.value;
    w = {0.0f, 0.0f, 0.0f, PositionTag(ox, oz)};
    if (frame.motion[2] <= 0.0f) return result;
    float footprint;
    if (frame.eye[3] > 0.0f) {
        const float dx = frame.eye[0] - ox, dy = frame.eye[1] - oy, dz = frame.eye[2] - oz;
        footprint = std::sqrt(dx*dx + dy*dy + dz*dz) * frame.eye[3] * shape[3] / scale;
    } else {
        footprint = frame.lod[0] * shape[3] / scale;
    }
    result.footprint = footprint;
    const float fade = 1.0f - Smooth01(frame.lod[2], frame.lod[3], footprint);
    if (fade <= 0.0f) return result;
    const float gustValue = gust.Sample((ox - frame.travel[0]) * (1.0f / 16.0f), (oz - frame.travel[1]) * (1.0f / 16.0f));
    const float seed = FractPart(ox * 0.1031f + oz * 0.11369f + shape[2] * 0.037f);
    w[0] = frame.motion[3] - (ox * frame.motion[0] + oz * frame.motion[1]) * 0.64f + seed * 0.42f;
    w[1] = fade * frame.motion[2] * (1.0f - shape[0]) * (0.43f + 0.57f * gustValue);
    w[2] = (frame.lod[1] > 0.0f && footprint < 0.95f) ? 1.0f - Smooth01(0.55f, 0.95f, footprint) : 0.0f;
    return result;
}

// 風の実装方式（計画 E5b-1 の比較構成）。Off = FX OFF（W0）。W5（transform feedback）は作らない（計画のゲートに従う）。
enum class WindImpl { Off = 0, W1 = 1, W2 = 2, W3 = 3, W4 = 4 };

inline bool ParseWindImpl(std::string_view text, WindImpl& out) {
    if (text == "off") out = WindImpl::Off;
    else if (text == "w1") out = WindImpl::W1;
    else if (text == "w2") out = WindImpl::W2;
    else if (text == "w3") out = WindImpl::W3;
    else if (text == "w4") out = WindImpl::W4;
    else return false;
    return true;
}

inline const char* WindImplName(WindImpl impl) {
    static constexpr const char* names[] = {"off", "w1", "w2", "w3", "w4"};
    return names[static_cast<int>(impl)];
}

// ABBA の条件 "A,B"（例: w1,w4 / off,w4）。ちょうど 2 つの有効な指定のときだけ true（out は変えない）。
inline bool ParseWindImplPair(std::string_view text, WindImpl& a, WindImpl& b) {
    const auto comma = text.find(',');
    if (comma == std::string_view::npos) return false;
    WindImpl x, y;
    if (!ParseWindImpl(text.substr(0, comma), x) || !ParseWindImpl(text.substr(comma + 1), y)) return false;
    a = x;
    b = y;
    return true;
}

// 起動時の判定: location 14（風）を使い、15 を E6/E7 用に残すので、頂点属性が 16 以上必要。足りなければ E5a の経路（頂点ごとの計算）へ戻す。
inline bool WindAttributeSupported(int maxVertexAttribs) { return maxVertexAttribs >= 16; }

// 風データの 1 フレーム分のキャッシュ。添字は配置行列のバッファ（allPacked）と同じ。
// 本描画・影・輪郭の各パスは同じ木を別々の順序・個数で詰め直すので、各パスは添字の並び（idx）で Gather し、行列と同じ順序の風データを作る。
struct InstanceWindSet {
    std::vector<std::array<float, 4>> values;
    std::vector<std::uint32_t> stamp;
    std::uint32_t serial = 1;
    std::size_t computed = 0;   // 診断: このフレームで計算した数

    void Resize(std::size_t count) {
        values.assign(count, {});
        stamp.assign(count, 0);
    }
    void NewFrame() { ++serial; computed = 0; }

    template<class F> const std::array<float, 4>& Get(std::size_t k, F&& compute) {
        if (stamp[k] != serial) {
            values[k] = compute(k);
            stamp[k] = serial;
            ++computed;
        }
        return values[k];
    }
    template<class F> void Gather(const std::vector<int>& idx, std::vector<std::array<float, 4>>& out, F&& compute) {
        out.resize(idx.size());
        for (std::size_t i = 0; i < idx.size(); ++i) out[i] = Get(std::size_t(idx[i]), compute);
    }
    template<class F> void GatherAll(std::vector<std::array<float, 4>>& out, F&& compute) {
        out.resize(values.size());
        for (std::size_t k = 0; k < values.size(); ++k) out[k] = Get(k, compute);
    }
};

}  // namespace envfx
