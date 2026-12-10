// E5b-S: shadow_cull.h（影を落とす物の「画面に影が届くか」の判定・影パスの計画）の単体テスト。
// raylib / GL に依存しない。tests/test_envfx_e5bs.py が cl でビルドして実行し、"TEST <名前> PASS|FAIL" の行を検査する。
#include "../src/shadow_cull.h"

#include <cmath>
#include <iostream>
#include <string>

namespace {
int gFailures = 0;
void Report(const std::string& name, bool ok, const std::string& detail = "")
{
    std::cout << "TEST " << name << (ok ? " PASS" : " FAIL") << (detail.empty() ? "" : " : " + detail) << "\n";
    if (!ok) ++gFailures;
}
using shadowcull::V3;
// 光は (0.48, 0.85, 0.55) の向き（光源のある側）から差す。伝播方向は -L。地面の高さ 0。
const V3 kLight = {0.43f, 0.76f, 0.49f};

// 正投影のカメラ: 原点を中心に、right = +x、up = +z（真上から見下ろす簡易形）、半幅 10・半高 6
shadowcull::ViewVolume TopOrtho()
{
    shadowcull::ViewVolume v;
    v.kind = shadowcull::ViewVolume::Kind::Ortho;
    v.origin = {0, 50, 0};
    v.right = {1, 0, 0};
    v.up = {0, 0, 1};
    v.halfW = 10.0f;
    v.halfH = 6.0f;
    return v;
}
} // namespace

int main()
{
    using namespace shadowcull;
    const float groundY = 0.0f;
    const float maxLen = 60.0f;

    // ---- 掃引の終点: 影は光の伝播方向（-L）へ、地面の高さまで伸びる
    {
        const V3 end = SweepEnd({0, 2, 0}, kLight, groundY, maxLen);
        const float t = 2.0f / kLight.y;
        Report("sweep_end_reaches_ground_along_minus_light", std::fabs(end.y - 0.0f) < 1e-4f &&
               std::fabs(end.x - (0 - kLight.x * t)) < 1e-4f && std::fabs(end.z - (0 - kLight.z * t)) < 1e-4f);
        const V3 below = SweepEnd({1, -1, 2}, kLight, groundY, maxLen);
        Report("sweep_end_below_ground_does_not_go_backwards", below.x == 1 && below.y == -1 && below.z == 2);
        const V3 flat = SweepEnd({0, 5, 0}, {0.99f, 0.0f, 0.1f}, groundY, maxLen);
        Report("sweep_end_horizontal_light_uses_max_length", std::fabs(flat.x + 0.99f * maxLen) < 1e-3f);
        const V3 grazing = SweepEnd({0, 50, 0}, {0.9f, 0.01f, 0.1f}, groundY, maxLen);
        Report("sweep_end_is_capped_by_max_length", std::fabs(grazing.x + 0.9f * maxLen) < 1e-3f);
    }

    // ---- 正投影カメラ
    {
        const ViewVolume cam = TopOrtho();
        Report("ortho_caster_inside_view_is_needed", ShadowReachesView(cam, {0, 1, 0}, 0.5f, kLight, groundY, maxLen));
        Report("ortho_caster_far_outside_is_not_needed", !ShadowReachesView(cam, {80, 1, 0}, 0.5f, kLight, groundY, maxLen));
        Report("ortho_caster_far_in_up_axis_is_not_needed", !ShadowReachesView(cam, {0, 1, -90}, 0.5f, kLight, groundY, maxLen));
        // 画面の少し外（x = 12）の背の高い物: 影が -L 方向（x が減る側）へ伸びて画面に入る → 必要
        Report("ortho_tall_caster_just_outside_whose_shadow_enters_is_needed",
               ShadowReachesView(cam, {12, 12, 0}, 0.5f, kLight, groundY, maxLen));
        // 同じ位置でも低い物（影が短い）は画面に届かない → 不要
        Report("ortho_low_caster_just_outside_is_not_needed", !ShadowReachesView(cam, {12, 0.5f, 0}, 0.5f, kLight, groundY, maxLen));
        // 影が伸びる向きと反対側（x = -12 は影が更に外側へ伸びる）の高い物は不要
        Report("ortho_caster_whose_shadow_goes_away_is_not_needed", !ShadowReachesView(cam, {-14, 12, 0}, 0.5f, kLight, groundY, maxLen));
        // 半径は余裕として効く: 画面の端のすぐ外の大きい球は必要
        Report("ortho_radius_extends_reach", ShadowReachesView(cam, {10.8f, 0.5f, 0}, 1.0f, kLight, groundY, maxLen) &&
               !ShadowReachesView(cam, {10.8f, 0.5f, 0}, 0.1f, kLight, groundY, maxLen));
    }

    // ---- 透視カメラ（6 平面。a x + b y + c z + d >= 0 が内側）
    {
        ViewVolume v;
        v.kind = ViewVolume::Kind::Planes;
        // x ∈ [-10, 10], z ∈ [-6, 6], y ∈ [-5, 100] の箱
        v.planes = {{{1, 0, 0, 10}, {-1, 0, 0, 10}, {0, 0, 1, 6}, {0, 0, -1, 6}, {0, 1, 0, 5}, {0, -1, 0, 100}}};
        v.planeCount = 6;
        Report("planes_caster_inside_is_needed", ShadowReachesView(v, {0, 1, 0}, 0.5f, kLight, groundY, maxLen));
        Report("planes_caster_far_outside_is_not_needed", !ShadowReachesView(v, {80, 1, 0}, 0.5f, kLight, groundY, maxLen));
        Report("planes_tall_caster_just_outside_whose_shadow_enters_is_needed", ShadowReachesView(v, {12, 12, 0}, 0.5f, kLight, groundY, maxLen));
        Report("planes_low_caster_just_outside_is_not_needed", !ShadowReachesView(v, {12, 0.5f, 0}, 0.5f, kLight, groundY, maxLen));
    }

    // ---- 保守性: 見えている点に影を落とす物は必ず「必要」と判定される（ランダム）
    {
        const ViewVolume cam = TopOrtho();
        uint32_t s = 12345;
        auto rnd = [&]() { s = s * 1664525u + 1013904223u; return (s >> 8) / float(1 << 24); };
        bool conservative = true;
        int needed = 0, total = 4000;
        for (int i = 0; i < total; ++i) {
            const V3 c = {rnd() * 60 - 30, rnd() * 10, rnd() * 40 - 20};
            const float r = 0.2f + rnd() * 1.5f;
            const bool answer = ShadowReachesView(cam, c, r, kLight, groundY, maxLen);
            needed += answer;
            // 球の中心から伝播方向へ地面まで伸ばした線上の点のうち、画面の矩形に入るものがあれば必要でなければならない
            const float tEnd = std::max(0.0f, (c.y - groundY) / kLight.y);
            for (int k = 0; k <= 64; ++k) {
                const float t = tEnd * k / 64.0f;
                const V3 p = {c.x - kLight.x * t, c.y - kLight.y * t, c.z - kLight.z * t};
                if (std::fabs(p.x) <= cam.halfW && std::fabs(p.z) <= cam.halfH && !answer) conservative = false;
            }
        }
        Report("ortho_never_culls_a_caster_whose_shadow_line_enters_the_view", conservative);
        Report("ortho_random_sample_culls_some_and_keeps_some", needed > 0 && needed < total, std::to_string(needed) + "/" + std::to_string(total));
    }

    // ---- 保守性（外接球の表面）: 球の表面の点が受け手の面へ落とす影が画面の範囲に入るなら、必ず「必要」と判定される。
    // 影の点は球の中心の影の線から最大 r / L.y（= 線形写像のノルム）ずれ得るので、半径をそのまま使うと漏れる（光の仰角が約 49° のとき）。
    {
        const ViewVolume cam = TopOrtho();
        uint32_t s = 777;
        auto rnd = [&]() { s = s * 1664525u + 1013904223u; return (s >> 8) / float(1 << 24); };
        const V3 light = [] { const float n = std::sqrt(kLight.x * kLight.x + kLight.y * kLight.y + kLight.z * kLight.z); return V3{kLight.x / n, kLight.y / n, kLight.z / n}; }();
        int leaks = 0, trials = 0;
        for (int i = 0; i < 6000; ++i) {
            const float r = 0.5f + rnd() * 3.5f;
            const float h = (i % 2) ? 0.25f : 0.0f;                       // 受け手の面の高さ（groundY = 0 以上）
            const V3 c = {rnd() * 50 - 25, h + rnd() * 12, rnd() * 30 - 15};   // 中心は受け手の面より上
            const bool answer = ShadowReachesView(cam, c, r, light, groundY, maxLen);
            if (answer) continue;
            ++trials;
            for (int k = 0; k < 400; ++k) {
                const float u = rnd() * 2 - 1, phi = rnd() * 6.2831853f, q = std::sqrt(1 - u * u);
                const V3 p = {c.x + r * q * std::cos(phi), c.y + r * u, c.z + r * q * std::sin(phi)};
                if (p.y < h) continue;                                      // 受け手の面より下の点は影を落とさない
                const float t = (p.y - h) / light.y;
                const V3 sh = {p.x - light.x * t, p.y - light.y * t, p.z - light.z * t};
                if (std::fabs(sh.x) <= cam.halfW && std::fabs(sh.z) <= cam.halfH) { ++leaks; break; }
            }
        }
        Report("ortho_never_culls_a_caster_whose_bounding_sphere_surface_shadow_enters_the_view", leaks == 0 && trials > 1000,
               "leaks=" + std::to_string(leaks) + " culled=" + std::to_string(trials));
        // 平面群でも同じ（箱 x∈[-10,10], z∈[-6,6]）
        ViewVolume v;
        v.kind = ViewVolume::Kind::Planes;
        v.planes = {{{1, 0, 0, 10}, {-1, 0, 0, 10}, {0, 0, 1, 6}, {0, 0, -1, 6}, {0, 1, 0, 5}, {0, -1, 0, 100}}};
        v.planeCount = 6;
        int pLeaks = 0;
        for (int i = 0; i < 6000; ++i) {
            const float r = 0.5f + rnd() * 3.5f;
            const V3 c = {rnd() * 50 - 25, rnd() * 12, rnd() * 30 - 15};
            if (ShadowReachesView(v, c, r, light, groundY, maxLen)) continue;
            for (int k = 0; k < 400; ++k) {
                const float u = rnd() * 2 - 1, phi = rnd() * 6.2831853f, q = std::sqrt(1 - u * u);
                const V3 p = {c.x + r * q * std::cos(phi), c.y + r * u, c.z + r * q * std::sin(phi)};
                if (p.y < 0) continue;
                const float t = p.y / light.y;
                const V3 sh = {p.x - light.x * t, 0.0f, p.z - light.z * t};
                if (std::fabs(sh.x) <= 10 && std::fabs(sh.z) <= 6) { ++pLeaks; break; }
            }
        }
        Report("planes_never_culls_a_caster_whose_bounding_sphere_surface_shadow_enters_the_view", pLeaks == 0, "leaks=" + std::to_string(pLeaks));
    }

    // ---- 影の最適化オプション（--shadow-opt / --bench-shadow-ab）: 画質を変えない最適化だけをここに置く
    {
        Options o;
        Report("options_struct_default_is_all_off", !o.cull && !o.skipShadowRigs && !o.skipMainRigs);
        Report("shipped_default_enables_every_lossless_option_and_no_diagnostics", DefaultOptions().cull &&
               !DefaultOptions().skipShadowRigs && !DefaultOptions().skipMainRigs);
        Report("parse_none_and_base_are_all_off", ParseOptions("none", o) && !o.cull && ParseOptions("base", o) && !o.cull);
        Report("parse_cull_turns_it_on", ParseOptions("cull", o) && o.cull);
        Report("parse_all_turns_every_lossless_option_on_but_not_diagnostics", ParseOptions("all", o) && o.cull && !o.skipShadowRigs && !o.skipMainRigs);
        // 診断トグル（ベンチ専用。ユニット 1 体あたりの費用をプロセス内の ABBA で測る）
        Report("parse_diagnostic_toggles", ParseOptions("diag_no_shadow_rigs", o) && o.skipShadowRigs && !o.skipMainRigs && !o.cull &&
               ParseOptions("diag_no_main_rigs", o) && o.skipMainRigs && !o.skipShadowRigs &&
               ParseOptions("cull+diag_no_main_rigs+diag_no_shadow_rigs", o) && o.cull && o.skipMainRigs && o.skipShadowRigs);
        Options keep;
        keep.cull = true;
        Report("parse_rejects_unknown_and_keeps_value", !ParseOptions("cull+bogus", keep) && keep.cull && !ParseOptions("", keep) && keep.cull);
        Options a, b;
        Report("parse_pair_for_abba", ParseOptionsPair("base,cull", a, b) && !a.cull && b.cull);
        Report("parse_pair_rejects_bad_input", !ParseOptionsPair("base", a, b) && !ParseOptionsPair("base,cull,all", a, b) && !ParseOptionsPair("base,x", a, b));
        Report("options_name_round_trips", [] {
            for (const char* text : {"base", "cull", "diag_no_shadow_rigs", "diag_no_main_rigs", "cull+diag_no_shadow_rigs"}) {
                Options x, y;
                if (!ParseOptions(text, x) || !ParseOptions(OptionsName(x), y)) return false;
                if (y.cull != x.cull || y.skipShadowRigs != x.skipShadowRigs || y.skipMainRigs != x.skipMainRigs) return false;
            }
            return std::string(OptionsName(Options{})) == "base";
        }());
    }

    std::cout << "SUMMARY failures=" << gFailures << "\n";
    return gFailures == 0 ? 0 : 1;
}
