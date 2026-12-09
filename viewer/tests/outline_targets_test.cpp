// E5b-O: outline_targets.h（輪郭線の対象抽出・矩形計算・モード解析）の単体テスト。
// raylib / GL に依存しない。tests/test_envfx_e5bo.py が cl でビルドして実行し、"TEST <名前> PASS|FAIL" の行を検査する。
#include "../src/outline_targets.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <string>
#include <vector>

namespace {

int gFailures = 0;

void Report(const std::string& name, bool ok, const std::string& detail = "")
{
    std::cout << "TEST " << name << (ok ? " PASS" : " FAIL") << (detail.empty() ? "" : " : " + detail) << "\n";
    if (!ok) ++gFailures;
}

struct Lcg
{
    uint32_t state;
    double Next01() { state = state * 1664525u + 1013904223u; return (state >> 8) / double(1 << 24); }
};

bool Contains(const outline::PixelRect& outer, const outline::PixelRect& inner)
{
    return outer.x0 <= inner.x0 && outer.y0 <= inner.y0 && outer.x1 >= inner.x1 && outer.y1 >= inner.y1;
}

// raylib の行列配置（m0..m15。x' = m0*x + m4*y + m8*z + m12）で、正投影 [-hw,hw]x[-hh,hh]、z は [near, far]、カメラは原点で -z を向く。
std::array<float, 16> Ortho(float hw, float hh, float zNear, float zFar)
{
    std::array<float, 16> m{};
    m[0] = 1.0f / hw; m[5] = 1.0f / hh; m[10] = -2.0f / (zFar - zNear); m[14] = -(zFar + zNear) / (zFar - zNear); m[15] = 1.0f;
    return m;
}

// 透視投影（縦 fov）。カメラは原点で -z を向く。
std::array<float, 16> Perspective(float fovyRad, float aspect, float zNear, float zFar)
{
    const float f = 1.0f / std::tan(fovyRad * 0.5f);
    std::array<float, 16> m{};
    m[0] = f / aspect; m[5] = f; m[10] = (zFar + zNear) / (zNear - zFar); m[11] = -1.0f; m[14] = 2.0f * zFar * zNear / (zNear - zFar);
    return m;
}

} // namespace

int main()
{
    using outline::Mode;
    using outline::PixelRect;

    // ---- モード解析（--outline-mode）
    {
        Mode m = Mode::Off;
        Report("parse_mode_accepts_the_three_names", outline::ParseMode("targets", m) && m == Mode::Targets &&
               outline::ParseMode("legacy", m) && m == Mode::Legacy && outline::ParseMode("off", m) && m == Mode::Off);
        Mode keep = Mode::Legacy;
        Report("parse_mode_rejects_unknown_and_keeps_value", !outline::ParseMode("all", keep) && !outline::ParseMode("", keep) &&
               !outline::ParseMode("Targets", keep) && keep == Mode::Legacy);
        Report("default_mode_is_targets", outline::DefaultMode() == Mode::Targets);
        Report("mode_names_round_trip", std::string(outline::ModeName(Mode::Targets)) == "targets" &&
               std::string(outline::ModeName(Mode::Legacy)) == "legacy" && std::string(outline::ModeName(Mode::Off)) == "off");
        Report("next_mode_cycles_targets_legacy_off", outline::NextMode(Mode::Targets) == Mode::Legacy &&
               outline::NextMode(Mode::Legacy) == Mode::Off && outline::NextMode(Mode::Off) == Mode::Targets);
        Mode a = Mode::Off, b = Mode::Off;
        Report("parse_mode_pair_for_abba", outline::ParseModePair("off,targets", a, b) && a == Mode::Off && b == Mode::Targets &&
               outline::ParseModePair("targets,legacy", a, b) && a == Mode::Targets && b == Mode::Legacy);
        Report("parse_mode_pair_rejects_bad_input", !outline::ParseModePair("off", a, b) && !outline::ParseModePair("off,", a, b) &&
               !outline::ParseModePair("off,x", a, b) && !outline::ParseModePair("off,targets,legacy", a, b));
    }

    // ---- 対象の分類（E5b-S Step 0 / D2）: 輪郭の対象は「アセットの役割」で決める。リグの有無は役割とは別の情報で、
    //      役割が輪郭ありのもの（キャラクター・宝箱）で、かつシーンの outline フラグが付いたものだけが対象になる。
    {
        using outline::Kind;
        using outline::Role;
        const Role allRoles[] = {Role::Character, Role::Chest, Role::Mechanism, Role::Terrain,
                                 Role::Building, Role::Vegetation, Role::Prop, Role::Effect};
        // 役割 × リグ有無 × フラグの全組み合わせ
        bool matrixOk = true;
        for (Role role : allRoles)
            for (int rigged = 0; rigged <= 1; ++rigged)
                for (int flag = 0; flag <= 1; ++flag) {
                    const bool eligible = role == Role::Character || role == Role::Chest;
                    const Kind expect = (!flag || !eligible) ? Kind::None : (rigged ? Kind::Rigged : Kind::StaticBatch);
                    if (outline::ClassifyTarget(flag, role, rigged != 0) != expect) matrixOk = false;
                }
        Report("classify_matrix_role_x_rig_x_flag", matrixOk);
        Report("classify_rigged_mechanism_is_not_a_target", outline::ClassifyTarget(1, Role::Mechanism, true) == Kind::None);
        Report("classify_static_character_is_batched", outline::ClassifyTarget(1, Role::Character, false) == Kind::StaticBatch);
        Report("classify_nonzero_flag_counts", outline::ClassifyTarget(2, Role::Character, true) == Kind::Rigged);
        Report("role_has_outline_only_character_and_chest", outline::RoleHasOutline(Role::Character) && outline::RoleHasOutline(Role::Chest) &&
               !outline::RoleHasOutline(Role::Mechanism) && !outline::RoleHasOutline(Role::Terrain) && !outline::RoleHasOutline(Role::Building) &&
               !outline::RoleHasOutline(Role::Vegetation) && !outline::RoleHasOutline(Role::Prop) && !outline::RoleHasOutline(Role::Effect));

        // 役割の決定: 明示 > 宝箱 > 植生の材質 > 環境材質 > リグあり=キャラクター > それ以外=静的プロップ
        outline::RoleHints h;
        h.rigged = true;
        Report("resolve_rigged_default_is_character", outline::ResolveRole(h) == Role::Character);
        h = {}; 
        Report("resolve_static_default_is_prop", outline::ResolveRole(h) == Role::Prop);
        h = {}; h.rigged = true; h.chest = true;
        Report("resolve_chest_sidecar_is_chest", outline::ResolveRole(h) == Role::Chest);
        h = {}; h.foliage = true;
        Report("resolve_foliage_material_is_vegetation", outline::ResolveRole(h) == Role::Vegetation);
        h = {}; h.envMaterial = true;
        Report("resolve_env_material_is_terrain", outline::ResolveRole(h) == Role::Terrain);
        h = {}; h.rigged = true; h.explicitRole = "mechanism";
        Report("resolve_explicit_role_overrides_rig", outline::ResolveRole(h) == Role::Mechanism);
        h = {}; h.explicitRole = "character";
        Report("resolve_explicit_character_on_static", outline::ResolveRole(h) == Role::Character);
        h = {}; h.rigged = true; h.explicitRole = "no_such_role";
        bool bad = false;
        Report("resolve_unknown_explicit_role_falls_back_and_flags", outline::ResolveRole(h, &bad) == Role::Character && bad);
        h = {}; h.rigged = true; h.explicitRole = "building";
        bad = true;
        Report("resolve_valid_explicit_role_clears_bad_flag", outline::ResolveRole(h, &bad) == Role::Building && !bad);

        Role r = Role::Prop;
        Report("parse_role_names_round_trip", [&] {
            for (Role role : allRoles) {
                Role back = Role::Prop;
                if (!outline::ParseRole(outline::RoleName(role), back) || back != role) return false;
            }
            return true;
        }());
        Report("parse_role_rejects_unknown_and_keeps_value", !outline::ParseRole("Character", r) && !outline::ParseRole("", r) &&
               !outline::ParseRole("tree", r) && r == Role::Prop);
    }

    // ---- 矩形
    {
        const PixelRect r{10, 20, 30, 50};
        Report("rect_area_and_empty", outline::Area(r) == 20 * 30 && !outline::Empty(r) && outline::Empty({5, 5, 5, 9}) &&
               outline::Empty({5, 5, 9, 4}) && outline::Area({5, 5, 5, 9}) == 0);
        const PixelRect e = outline::Expand(r, 4);
        Report("rect_expand_grows_each_side", e.x0 == 6 && e.y0 == 16 && e.x1 == 34 && e.y1 == 54);
        const PixelRect c = outline::Clip({-10, -10, 2000, 800}, 1280, 720);
        Report("rect_clip_to_screen", c.x0 == 0 && c.y0 == 0 && c.x1 == 1280 && c.y1 == 720);
        Report("rect_clip_outside_is_empty", outline::Empty(outline::Clip({1300, 10, 1400, 40}, 1280, 720)));
        const PixelRect u = outline::Union({0, 0, 10, 10}, {20, 5, 30, 40});
        Report("rect_union_is_bounding_box", u.x0 == 0 && u.y0 == 0 && u.x1 == 30 && u.y1 == 40);
        Report("rect_union_ignores_empty", outline::Union({0, 0, 0, 0}, r).x0 == r.x0 && outline::Union(r, {0, 0, 0, 0}).y1 == r.y1);
        Report("rect_overlaps", outline::Overlaps({0, 0, 10, 10}, {9, 9, 20, 20}) && !outline::Overlaps({0, 0, 10, 10}, {10, 0, 20, 10}));
    }

    // ---- 矩形の統合: 対象数に関わらず、フィルタの draw call 数（= 矩形数）を上限以下にする。すべての入力を覆う。
    {
        const std::vector<PixelRect> single = {{10, 10, 50, 50}};
        const auto one = outline::MergeRects(single, 4);
        Report("merge_single_unchanged", one.size() == 1 && one[0].x0 == 10 && one[0].y1 == 50);
        Report("merge_empty_input_gives_nothing", outline::MergeRects({}, 4).empty());
        const std::vector<PixelRect> far = {{0, 0, 10, 10}, {200, 0, 210, 10}, {400, 300, 410, 310}};
        Report("merge_disjoint_within_limit_unchanged", outline::MergeRects(far, 4).size() == 3);
        const std::vector<PixelRect> overlapping = {{0, 0, 30, 30}, {20, 20, 60, 60}, {100, 100, 120, 120}};
        const auto merged = outline::MergeRects(overlapping, 4);
        Report("merge_overlapping_are_unified", merged.size() == 2);
        // ばらばらの 200 個でも、上限（4）を超えない。かつ各入力はどれかの出力に含まれる。
        Lcg rng{12345u};
        std::vector<PixelRect> many;
        for (int i = 0; i < 200; ++i)
        {
            const int x = static_cast<int>(rng.Next01() * 1200), y = static_cast<int>(rng.Next01() * 650);
            many.push_back({x, y, x + 10 + static_cast<int>(rng.Next01() * 40), y + 10 + static_cast<int>(rng.Next01() * 40)});
        }
        const auto capped = outline::MergeRects(many, 4);
        bool covered = true;
        for (const auto& in : many)
            covered = covered && std::any_of(capped.begin(), capped.end(), [&](const PixelRect& out) { return Contains(out, in); });
        Report("merge_caps_count_for_many_inputs", capped.size() <= 4 && !capped.empty());
        Report("merge_output_covers_every_input", covered);
        Report("merge_limit_one_gives_the_bounding_box", [&] {
            const auto one2 = outline::MergeRects(many, 1);
            return one2.size() == 1 && std::all_of(many.begin(), many.end(), [&](const PixelRect& in) { return Contains(one2[0], in); });
        }());
        // 2 つの離れた塊と 1 つの外れ値で上限 2 のとき、近い方同士を先に統合する（外れ値と塊を統合しない）。
        const std::vector<PixelRect> clusters = {{0, 0, 10, 10}, {12, 0, 22, 10}, {600, 600, 610, 610}};
        const auto two = outline::MergeRects(clusters, 2);
        Report("merge_prefers_the_cheapest_union", two.size() == 2 && std::any_of(two.begin(), two.end(), [](const PixelRect& r) {
                   return r.x0 == 0 && r.x1 == 22 && r.y1 == 10; }));
        Report("merge_ignores_empty_rects", outline::MergeRects({{5, 5, 5, 5}, {0, 0, 4, 4}}, 4).size() == 1);
    }

    // ---- フィルタ矩形の計画: 余白で広げ、画面に切り詰め、空を除き、統合する。
    {
        const auto rects = outline::PlanFilterRects({{100, 100, 140, 180}, {1270, 700, 1300, 740}}, 8, 1280, 720, 4);
        bool ok = rects.size() == 2;
        for (const auto& r : rects) ok = ok && r.x0 >= 0 && r.y0 >= 0 && r.x1 <= 1280 && r.y1 <= 720 && !outline::Empty(r);
        Report("plan_expands_and_clips", ok);
        Report("plan_without_targets_is_empty", outline::PlanFilterRects({}, 8, 1280, 720, 4).empty());
        Report("plan_off_screen_targets_are_dropped", outline::PlanFilterRects({{2000, 0, 2100, 50}}, 8, 1280, 720, 4).empty());
    }

    // ---- 球の画面矩形（GL 座標: 原点は左下）
    {
        // 正投影: 半幅 8 m・半高 4.5 m を 1280x720 へ。原点の半径 1 m の球 → 中心 (640,360)、半径 80 px。
        const auto m = Ortho(8.0f, 4.5f, 0.1f, 100.0f);
        PixelRect r{};
        const bool ok = outline::ProjectSphereRect(m.data(), 0, 0, -10, 1.0f, 1280, 720, r);
        Report("project_ortho_sphere_rect", ok && r.x0 <= 560 && r.x0 >= 556 && r.x1 >= 720 && r.x1 <= 724 && r.y0 <= 280 && r.y0 >= 276 &&
               r.y1 >= 440 && r.y1 <= 444, "x " + std::to_string(r.x0) + ".." + std::to_string(r.x1) + " y " + std::to_string(r.y0) + ".." + std::to_string(r.y1));
        PixelRect up{};
        Report("project_ortho_up_is_gl_up", outline::ProjectSphereRect(m.data(), 0, 2.25f, -10, 0.5f, 1280, 720, up) && (up.y0 + up.y1) / 2 > 360);
        // 透視: 十分に前方なら矩形が得られ、球を覆う。カメラの後ろ・めり込みは false（呼び出し側が全画面にする）。
        const auto p = Perspective(0.8f, 16.0f / 9.0f, 0.1f, 100.0f);
        PixelRect pr{};
        Report("project_perspective_in_front", outline::ProjectSphereRect(p.data(), 0, 0, -10, 1.0f, 1280, 720, pr) && pr.x0 < 640 && pr.x1 > 640);
        Report("project_behind_camera_fails", !outline::ProjectSphereRect(p.data(), 0, 0, 5, 1.0f, 1280, 720, pr));
        Report("project_sphere_straddling_the_near_plane_fails", !outline::ProjectSphereRect(p.data(), 0, 0, -0.5f, 1.0f, 1280, 720, pr));
    }

    std::cout << "SUMMARY failures=" << gFailures << "\n";
    return gFailures == 0 ? 0 : 1;
}
