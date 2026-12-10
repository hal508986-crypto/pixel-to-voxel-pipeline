#pragma once
// E5b-S: 影パスのカリング判定（純粋ロジック。raylib / GL に依存しない。単体テスト: viewer/tests/shadow_cull_test.cpp）。
//
// 影を落とす物（球で近似）が、カメラに映る範囲に影を落とし得るかを判定する。
// 光は光源のある側の向き L（単位ベクトル、y > 0）から差し、影は伝播方向 -L へ伸びる。
// 球の中心から -L 方向に地面の高さ groundY まで伸ばした線分を半径 r / L.y ぶん太らせた領域（掃引した球）が、
// カメラの見える範囲（ビューボリューム）と交わらなければ、その物の影は画面に映らないので影パスから外してよい。
// 判定は保守的（映るかもしれない物は必ず「必要」と答える）。画素は変わらない。
//   - 地面より下に受け手は無い、という前提（groundY はシーンの最も低い面より下に取る）。
//   - ビューボリュームの奥行き（正投影の前後）は無限として扱う（保守側）。

#include <algorithm>
#include <array>
#include <cmath>
#include <string>
#include <string_view>

namespace shadowcull {

struct V3 { float x = 0, y = 0, z = 0; };

inline float Dot(const V3& a, const V3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline V3 Sub(const V3& a, const V3& b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }

struct Plane { float a = 0, b = 0, c = 0, d = 0; };  // a x + b y + c z + d >= 0 が内側

struct ViewVolume
{
    enum class Kind { Ortho, Planes } kind = Kind::Ortho;
    // 正投影: origin を通り、right・up に直交する帯（半幅 halfW・半高 halfH）。奥行きは無限。
    V3 origin, right, up;
    float halfW = 1.0f, halfH = 1.0f;
    // 平面群（透視・任意の視錐台）。内向き法線は単位ベクトル。
    std::array<Plane, 6> planes{};
    int planeCount = 0;
};

// 影の掃引の終点。L.y が小さい（水平に近い）とき、または地面が遠すぎるときは maxLen で打ち切る。中心が地面より下なら動かさない。
inline V3 SweepEnd(const V3& c, const V3& lightDir, float groundY, float maxLen)
{
    float t = maxLen;
    if (lightDir.y > 1e-3f) t = std::min(maxLen, std::max(0.0f, (c.y - groundY) / lightDir.y));
    return {c.x - lightDir.x * t, c.y - lightDir.y * t, c.z - lightDir.z * t};
}

// 影が画面に映り得るなら true。false のときだけ、その物を影パスから外してよい。
// 球の表面の点の影は、中心の影の線から最大 r / L.y（光の方向に沿った射影の線形写像のノルム）までずれる。
// 判定の半径はこの値にして、外接球の上で厳密に保守的にする（L.y が小さい・0 以下のときは常に「必要」）。
inline bool ShadowReachesView(const ViewVolume& view, const V3& center, float rawRadius, const V3& lightDir, float groundY, float maxLen)
{
    if (!(lightDir.y > 1e-3f)) return true;
    const float radius = rawRadius / lightDir.y;
    const V3 a = center, b = SweepEnd(center, lightDir, groundY, maxLen);
    if (view.kind == ViewVolume::Kind::Ortho) {
        const V3 da = Sub(a, view.origin), db = Sub(b, view.origin);
        const float ax = Dot(da, view.right), bx = Dot(db, view.right);
        if (std::max(ax, bx) + radius < -view.halfW || std::min(ax, bx) - radius > view.halfW) return false;
        const float ay = Dot(da, view.up), by = Dot(db, view.up);
        if (std::max(ay, by) + radius < -view.halfH || std::min(ay, by) - radius > view.halfH) return false;
        return true;
    }
    for (int i = 0; i < view.planeCount; ++i) {
        const Plane& p = view.planes[static_cast<size_t>(i)];
        const float da = p.a * a.x + p.b * a.y + p.c * a.z + p.d;
        const float db = p.a * b.x + p.b * b.y + p.c * b.z + p.d;
        if (da < -radius && db < -radius) return false;
    }
    return true;
}

// 影の最適化のオプション。画質を変えない最適化だけを置く（画質を変える案は別のフラグで扱い、既定にしない）。
struct Options
{
    bool cull = false;  // 画面に影が届かない caster を影パスから外す（ShadowReachesView）
    // 診断（ベンチ専用。画が変わるので製品の既定にはしない）。ユニット 1 体あたりの費用をプロセス内の ABBA で測るために使う。
    bool skipShadowRigs = false;  // 影パスで骨付きを描かない
    bool skipMainRigs = false;    // 主描画で骨付きを描かない
};

// 製品の既定: 画質を変えない最適化をすべて ON、診断は OFF。
inline Options DefaultOptions()
{
    Options o;
    o.cull = true;
    return o;
}

// "none" / "base" = すべて OFF、"all" = 画質を変えない最適化をすべて ON（診断は含めない）、
// それ以外は '+' で区切った名前（cull / diag_no_shadow_rigs / diag_no_main_rigs）。未知の名前・空は false（out は変えない）。
inline bool ParseOptions(std::string_view text, Options& out)
{
    if (text.empty()) return false;
    Options next;
    if (text == "none" || text == "base") { out = next; return true; }
    if (text == "all") { out = DefaultOptions(); return true; }
    while (!text.empty()) {
        const auto plus = text.find('+');
        const auto name = text.substr(0, plus);
        if (name == "cull") next.cull = true;
        else if (name == "diag_no_shadow_rigs") next.skipShadowRigs = true;
        else if (name == "diag_no_main_rigs") next.skipMainRigs = true;
        else return false;
        if (plus == std::string_view::npos) break;
        text.remove_prefix(plus + 1);
        if (text.empty()) return false;
    }
    out = next;
    return true;
}

// ABBA の条件 "A,B"（例: base,cull）。ちょうど 2 つの有効なオプション指定のときだけ true。
inline bool ParseOptionsPair(std::string_view text, Options& a, Options& b)
{
    const auto comma = text.find(',');
    if (comma == std::string_view::npos) return false;
    const auto first = text.substr(0, comma), second = text.substr(comma + 1);
    if (second.find(',') != std::string_view::npos) return false;
    Options x, y;
    if (!ParseOptions(first, x) || !ParseOptions(second, y)) return false;
    a = x;
    b = y;
    return true;
}

inline std::string OptionsName(const Options& o)
{
    std::string name;
    const auto add = [&](bool on, const char* part) { if (on) name += (name.empty() ? "" : "+") + std::string(part); };
    add(o.cull, "cull");
    add(o.skipShadowRigs, "diag_no_shadow_rigs");
    add(o.skipMainRigs, "diag_no_main_rigs");
    return name.empty() ? "base" : name;
}

} // namespace shadowcull
