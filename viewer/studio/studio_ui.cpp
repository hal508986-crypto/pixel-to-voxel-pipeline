#include "studio_ui.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <filesystem>

namespace studio {

namespace {

constexpr int kBrowserWidth = 276;
constexpr int kToolbarHeight = 42;
constexpr int kBottomBarHeight = 70;

struct UiColors {
    static constexpr Color PanelBg      = { 20, 24, 34, 238 };
    static constexpr Color PanelHeader  = { 26, 32, 46, 255 };
    static constexpr Color Border       = { 54, 65, 88, 255 };
    static constexpr Color BtnNormal    = { 36, 44, 62, 255 };
    static constexpr Color BtnHover     = { 50, 62, 88, 255 };
    static constexpr Color BtnActive    = { 44, 118, 178, 255 };
    static constexpr Color AccentCyan   = { 86, 212, 248, 255 };
    static constexpr Color AccentAmber  = { 248, 182, 72, 255 };
    static constexpr Color AccentGreen  = { 102, 214, 146, 255 };
    static constexpr Color TextMain     = { 234, 240, 248, 255 };
    static constexpr Color TextMuted    = { 150, 164, 186, 255 };
    static constexpr Color RowHover     = { 38, 48, 68, 255 };
    static constexpr Color RowSelected  = { 38, 86, 134, 255 };
};

std::string FitTextRight(const std::string& s, int maxWidthPx, int fontSize) {
    if (MeasureText(s.c_str(), fontSize) <= maxWidthPx) return s;
    std::string out = s;
    while (out.size() > 3 && MeasureText((out + "...").c_str(), fontSize) > maxWidthPx) {
        out.pop_back();
    }
    return out + "...";
}

bool DrawButton(Rectangle r, const char* label, bool active, bool accentWarn = false, int fontSize = 13) {
    Vector2 m = GetMousePosition();
    bool hover = CheckCollisionPointRec(m, r);
    Color bg = active ? (accentWarn ? Color{ 182, 108, 38, 255 } : UiColors::BtnActive)
                      : (hover ? UiColors::BtnHover : UiColors::BtnNormal);
    DrawRectangleRec(r, bg);
    DrawRectangleLinesEx(r, 1.0f, active ? UiColors::AccentCyan : UiColors::Border);
    int tw = MeasureText(label, fontSize);
    int tx = static_cast<int>(r.x + (r.width - tw) * 0.5f);
    int ty = static_cast<int>(r.y + (r.height - fontSize) * 0.5f);
    DrawText(label, tx, ty, fontSize, UiColors::TextMain);
    return hover && IsMouseButtonPressed(MOUSE_BUTTON_LEFT);
}

Rectangle GetBrowserRect(const StudioAppState& st, int screenH) {
    if (!st.showUi || !st.showBrowser) return { 0, 0, 0, 0 };
    return { 0.0f, 0.0f, static_cast<float>(kBrowserWidth), static_cast<float>(screenH - kBottomBarHeight) };
}

Rectangle GetToolbarRect(const StudioAppState& st, int screenW) {
    if (!st.showUi) return { 0, 0, 0, 0 };
    float x = st.showBrowser ? static_cast<float>(kBrowserWidth) : 0.0f;
    return { x, 0.0f, static_cast<float>(screenW) - x, static_cast<float>(kToolbarHeight) };
}

Rectangle GetBottomBarRect(const StudioAppState& st, int screenW, int screenH) {
    if (!st.showUi) return { 0, 0, 0, 0 };
    return { 0.0f, static_cast<float>(screenH - kBottomBarHeight), static_cast<float>(screenW), static_cast<float>(kBottomBarHeight) };
}

bool IsMouseOverUi(const StudioAppState& st, Vector2 m, int screenW, int screenH) {
    if (!st.showUi) return false;
    if (st.showBrowser && CheckCollisionPointRec(m, GetBrowserRect(st, screenH))) return true;
    if (CheckCollisionPointRec(m, GetToolbarRect(st, screenW))) return true;
    if (CheckCollisionPointRec(m, GetBottomBarRect(st, screenW, screenH))) return true;
    return false;
}

VfxStyleMode CycleVfxStyle(VfxStyleMode cur) {
    int next = (static_cast<int>(cur) + 1) % 8;
    return static_cast<VfxStyleMode>(next);
}

ArcanaSpellMode CycleArcanaSpell(ArcanaSpellMode cur) {
    int next = (static_cast<int>(cur) + 1) % 6;
    return static_cast<ArcanaSpellMode>(next);
}

EnvFxPreset CycleEnvFxPreset(EnvFxPreset cur) {
    int next = (static_cast<int>(cur) + 1) % 7;
    return static_cast<EnvFxPreset>(next);
}

float CyclePlaybackSpeed(float cur) {
    const float speeds[] = { 0.25f, 0.5f, 1.0f, 1.5f, 2.0f };
    for (int i = 0; i < 5; ++i) {
        if (std::abs(cur - speeds[i]) < 0.05f) return speeds[(i + 1) % 5];
    }
    return 1.0f;
}

} // namespace

void SetStudioToast(StudioAppState& st, const std::string& msg, float seconds) {
    st.toastText = msg;
    st.toastTimer = seconds;
}

StudioUiActions UpdateStudioInteractions(StudioAppState& st, int screenW, int screenH) {
    StudioUiActions act{};
    const Vector2 mouse = GetMousePosition();
    const float wheel = GetMouseWheelMove();

    if (st.toastTimer > 0.0f) {
        st.toastTimer = std::max(0.0f, st.toastTimer - GetFrameTime());
    }

    // Text input for browser search box
    if (st.searchFocused && st.showUi && st.showBrowser) {
        int ch = GetCharPressed();
        while (ch > 0) {
            if (ch >= 32 && ch <= 126 && st.searchFilter.size() < 48) {
                st.searchFilter.push_back(static_cast<char>(ch));
                st.browserScrollY = 0.0f;
            }
            ch = GetCharPressed();
        }
        if (IsKeyPressed(KEY_BACKSPACE) && !st.searchFilter.empty()) {
            st.searchFilter.pop_back();
            st.browserScrollY = 0.0f;
        }
        if (IsKeyPressed(KEY_ESCAPE) || IsKeyPressed(KEY_ENTER)) {
            st.searchFocused = false;
        }
    }

    // Global keyboard shortcuts (disabled while typing in search box)
    if (!st.searchFocused) {
        if (IsKeyPressed(KEY_TAB)) st.showBrowser = !st.showBrowser;
        if (IsKeyPressed(KEY_H)) st.showUi = !st.showUi;
        if (IsKeyPressed(KEY_O)) {
            if (IsKeyDown(KEY_LEFT_SHIFT) || IsKeyDown(KEY_RIGHT_SHIFT)) act.openGlb = true;
            else act.openFolder = true;
        }
        if (IsKeyPressed(KEY_V)) {
            if (st.vfxStyle == VfxStyleMode::Off) {
                st.vfxStyle = (st.lastNonOffStyle == VfxStyleMode::Off) ? VfxStyleMode::Auto : st.lastNonOffStyle;
            } else {
                st.lastNonOffStyle = st.vfxStyle;
                st.vfxStyle = VfxStyleMode::Off;
            }
        }
        if (IsKeyPressed(KEY_K)) st.outlineEnabled = !st.outlineEnabled;
        if (IsKeyPressed(KEY_M)) {
            st.arcanaSpell = CycleArcanaSpell(st.arcanaSpell);
            act.arcanaSpellChanged = true;
        }
        if (IsKeyPressed(KEY_T) && st.arcanaSpell != ArcanaSpellMode::None) {
            st.showArcanaTiles = !st.showArcanaTiles;
            SetStudioToast(st, st.showArcanaTiles ? "SRPG AoE Tiles: ON" : "SRPG AoE Tiles: OFF", 1.8f);
        }
        if (IsKeyPressed(KEY_E)) st.envFxPreset = CycleEnvFxPreset(st.envFxPreset);
        if (IsKeyPressed(KEY_P)) st.showPip = !st.showPip;
        if (IsKeyPressed(KEY_F12)) act.toggleScreenshot = true;
        if (IsKeyPressed(KEY_R)) act.resetCamera = true;
        if (IsKeyPressed(KEY_ONE))   { st.cam.yawDeg = -45.0f; st.cam.pitchDeg = 20.0f; }
        if (IsKeyPressed(KEY_TWO))   { st.cam.yawDeg = 0.0f;   st.cam.pitchDeg = 10.0f; }
        if (IsKeyPressed(KEY_THREE)) { st.cam.yawDeg = 90.0f;  st.cam.pitchDeg = 10.0f; }
        if (IsKeyPressed(KEY_FOUR))  { st.cam.yawDeg = -45.0f; st.cam.pitchDeg = 65.0f; }

        if (!st.activeAssetIsStatic || st.arcanaSpell != ArcanaSpellMode::None) {
            if (IsKeyPressed(KEY_SPACE)) st.playing = !st.playing;
            if (IsKeyPressed(KEY_L)) st.loopAnim = !st.loopAnim;
            if (IsKeyPressed(KEY_LEFT) || IsKeyPressed(KEY_COMMA)) {
                st.playing = false;
                st.frame24 = std::max(0.0f, st.frame24 - 1.0f);
            }
            if (IsKeyPressed(KEY_RIGHT) || IsKeyPressed(KEY_PERIOD)) {
                st.playing = false;
                st.frame24 = std::min(st.maxFrame24, st.frame24 + 1.0f);
            }
            if (!st.activeAssetIsStatic) {
                if (IsKeyPressed(KEY_LEFT_BRACKET)) act.clipDelta = -1;
                if (IsKeyPressed(KEY_RIGHT_BRACKET)) act.clipDelta = +1;
            }
        }
    }

    // Browser scroll when mouse is inside left panel
    if (st.showUi && st.showBrowser && CheckCollisionPointRec(mouse, GetBrowserRect(st, screenH))) {
        if (std::abs(wheel) > 0.01f) {
            st.browserScrollY = std::max(0.0f, st.browserScrollY - wheel * 38.0f);
        }
    } else if (!IsMouseOverUi(st, mouse, screenW, screenH)) {
        // Viewport mouse zoom & orbit/pan
        if (std::abs(wheel) > 0.01f) {
            float factor = (wheel > 0.0f) ? 0.88f : 1.136f;
            st.cam.orthoSize = std::clamp(st.cam.orthoSize * factor, 0.35f, 36.0f);
        }
        if (IsMouseButtonPressed(MOUSE_BUTTON_LEFT)) {
            st.searchFocused = false;
            if (IsKeyDown(KEY_LEFT_SHIFT) || IsKeyDown(KEY_RIGHT_SHIFT)) st.draggingPan = true;
            else st.draggingOrbit = true;
            st.lastMousePos = mouse;
        }
        if (IsMouseButtonPressed(MOUSE_BUTTON_RIGHT) || IsMouseButtonPressed(MOUSE_BUTTON_MIDDLE)) {
            st.searchFocused = false;
            st.draggingPan = true;
            st.lastMousePos = mouse;
        }
    }

    if (IsMouseButtonReleased(MOUSE_BUTTON_LEFT)) st.draggingOrbit = false;
    if (IsMouseButtonReleased(MOUSE_BUTTON_RIGHT) || IsMouseButtonReleased(MOUSE_BUTTON_MIDDLE) || IsMouseButtonReleased(MOUSE_BUTTON_LEFT)) {
        if (!IsMouseButtonDown(MOUSE_BUTTON_RIGHT) && !IsMouseButtonDown(MOUSE_BUTTON_MIDDLE) && !IsMouseButtonDown(MOUSE_BUTTON_LEFT)) {
            st.draggingPan = false;
        }
    }

    Vector2 delta{ mouse.x - st.lastMousePos.x, mouse.y - st.lastMousePos.y };
    st.lastMousePos = mouse;

    if (st.draggingOrbit) {
        st.cam.yawDeg -= delta.x * 0.45f;
        st.cam.pitchDeg = std::clamp(st.cam.pitchDeg + delta.y * 0.35f, -75.0f, 85.0f);
    }
    if (st.draggingPan) {
        Camera3D c = st.cam.BuildCamera();
        Vector3 fwd = Vector3Normalize(Vector3Subtract(c.target, c.position));
        Vector3 right = Vector3Normalize(Vector3CrossProduct(fwd, c.up));
        Vector3 up = Vector3CrossProduct(right, fwd);
        float pxScale = st.cam.orthoSize / static_cast<float>(std::max(1, screenH));
        st.cam.target = Vector3Add(st.cam.target, Vector3Scale(right, -delta.x * pxScale));
        st.cam.target = Vector3Add(st.cam.target, Vector3Scale(up, delta.y * pxScale));
    }

    return act;
}

void DrawStudioViewportAndUi(
    StudioAppState& st,
    const StudioRenderer& renderer,
    int screenW,
    int screenH,
    StudioUiActions* outClickActions)
{
    StudioUiActions dummy{};
    StudioUiActions& act = outClickActions ? *outClickActions : dummy;

    // 1. Blit 3D scene RenderTexture into the open canvas area (flip Y for OpenGL RT)
    if (renderer.sceneRt.id != 0) {
        const float canvasX = (st.showUi && st.showBrowser) ? static_cast<float>(kBrowserWidth) : 0.0f;
        const float canvasY = st.showUi ? static_cast<float>(kToolbarHeight) : 0.0f;
        const float canvasW = std::max(1.0f, static_cast<float>(screenW) - canvasX);
        const float canvasH = std::max(1.0f, static_cast<float>(screenH) - canvasY - (st.showUi ? static_cast<float>(kBottomBarHeight) : 0.0f));
        Rectangle src = { 0.0f, 0.0f, static_cast<float>(renderer.rtWidth), -static_cast<float>(renderer.rtHeight) };
        Rectangle dst = { canvasX, canvasY, canvasW, canvasH };
        DrawTexturePro(renderer.sceneRt.texture, src, dst, { 0.0f, 0.0f }, 0.0f, WHITE);
    }

    // 2. 64px Nearest-Neighbor PiP card (bottom-right above bottom bar)
    if (st.showPip && renderer.pipRt.id != 0) {
        const float pipSize = 192.0f;
        const float margin = 14.0f;
        const float bottomOffset = st.showUi ? static_cast<float>(kBottomBarHeight) : 0.0f;
        Rectangle card = {
            static_cast<float>(screenW) - pipSize - margin,
            static_cast<float>(screenH) - bottomOffset - pipSize - margin,
            pipSize,
            pipSize + 22.0f
        };
        DrawRectangleRec(card, UiColors::PanelBg);
        DrawRectangleLinesEx(card, 1.0f, UiColors::Border);
        DrawText("64px Pixel PiP", static_cast<int>(card.x + 8), static_cast<int>(card.y + 4), 12, UiColors::AccentCyan);
        Rectangle srcPip = { 0.0f, 0.0f, 64.0f, -64.0f };
        Rectangle dstPip = { card.x + 2.0f, card.y + 20.0f, pipSize - 4.0f, pipSize - 4.0f };
        DrawTexturePro(renderer.pipRt.texture, srcPip, dstPip, { 0.0f, 0.0f }, 0.0f, WHITE);
    }

    if (!st.showUi) return;

    // 3. Left Asset Browser Panel
    if (st.showBrowser) {
        Rectangle panel = GetBrowserRect(st, screenH);
        DrawRectangleRec(panel, UiColors::PanelBg);
        DrawRectangleLinesEx(panel, 1.0f, UiColors::Border);

        DrawRectangle(0, 0, kBrowserWidth, 42, UiColors::PanelHeader);
        DrawText("VOXEL STUDIO", 12, 8, 15, UiColors::AccentCyan);
        std::string folderLabel = st.catalog.rootDirUtf8.empty()
            ? "(No Folder)"
            : std::filesystem::path(st.catalog.rootDirUtf8).filename().string();
        if (folderLabel.empty()) folderLabel = st.catalog.rootDirUtf8;
        std::string cntText = TextFormat("%zu GLBs", st.catalog.entries.size());
        DrawText(FitTextRight(folderLabel, 170, 11).c_str(), 12, 26, 11, UiColors::TextMuted);
        DrawText(cntText.c_str(), kBrowserWidth - MeasureText(cntText.c_str(), 11) - 10, 26, 11, UiColors::AccentGreen);

        // Category filter tabs
        const float tabW = (kBrowserWidth - 20.0f) / 3.0f;
        if (DrawButton({ 8.0f, 48.0f, tabW - 2.0f, 24.0f }, "All", st.browserCategory == AssetCategory::All, false, 12)) {
            st.browserCategory = AssetCategory::All;
            st.browserScrollY = 0.0f;
        }
        if (DrawButton({ 10.0f + tabW, 48.0f, tabW - 2.0f, 24.0f }, "Char", st.browserCategory == AssetCategory::Char, false, 12)) {
            st.browserCategory = AssetCategory::Char;
            st.browserScrollY = 0.0f;
        }
        if (DrawButton({ 12.0f + tabW * 2.0f, 48.0f, tabW - 2.0f, 24.0f }, "Prop/Map", st.browserCategory == AssetCategory::PropMap, false, 12)) {
            st.browserCategory = AssetCategory::PropMap;
            st.browserScrollY = 0.0f;
        }

        // Search input box
        Rectangle searchBox = { 8.0f, 78.0f, kBrowserWidth - 16.0f, 26.0f };
        DrawRectangleRec(searchBox, Color{ 14, 18, 26, 255 });
        DrawRectangleLinesEx(searchBox, 1.0f, st.searchFocused ? UiColors::AccentCyan : UiColors::Border);
        if (CheckCollisionPointRec(GetMousePosition(), searchBox) && IsMouseButtonPressed(MOUSE_BUTTON_LEFT)) {
            st.searchFocused = true;
        }
        if (st.searchFilter.empty()) {
            DrawText(st.searchFocused ? "|" : "Search GLB...", static_cast<int>(searchBox.x + 8), static_cast<int>(searchBox.y + 7), 12, UiColors::TextMuted);
        } else {
            std::string disp = st.searchFilter + (st.searchFocused ? "_" : "");
            DrawText(FitTextRight(disp, kBrowserWidth - 46, 12).c_str(), static_cast<int>(searchBox.x + 8), static_cast<int>(searchBox.y + 7), 12, UiColors::TextMain);
            Rectangle clrBtn = { searchBox.x + searchBox.width - 22.0f, searchBox.y + 3.0f, 18.0f, 20.0f };
            if (DrawButton(clrBtn, "x", false, false, 11)) {
                st.searchFilter.clear();
                st.browserScrollY = 0.0f;
            }
        }

        // Scrollable asset list
        Rectangle listArea = { 6.0f, 110.0f, kBrowserWidth - 12.0f, panel.height - 116.0f };
        std::vector<size_t> indices = st.catalog.FilterIndices(st.browserCategory, st.searchFilter);
        const float rowH = 38.0f;
        float maxScroll = std::max(0.0f, static_cast<float>(indices.size()) * rowH - listArea.height);
        st.browserScrollY = std::clamp(st.browserScrollY, 0.0f, maxScroll);

        BeginScissorMode(static_cast<int>(listArea.x), static_cast<int>(listArea.y),
                         static_cast<int>(listArea.width), static_cast<int>(listArea.height));

        if (indices.empty()) {
            DrawText("Drop folder or GLB here", static_cast<int>(listArea.x + 14), static_cast<int>(listArea.y + 18), 12, UiColors::TextMuted);
            DrawText("or press [O] Open Folder", static_cast<int>(listArea.x + 14), static_cast<int>(listArea.y + 36), 12, UiColors::TextMuted);
        }

        const Vector2 mouse = GetMousePosition();
        for (size_t k = 0; k < indices.size(); ++k) {
            size_t idx = indices[k];
            const AssetEntry& e = st.catalog.entries[idx];
            float ry = listArea.y + static_cast<float>(k) * rowH - st.browserScrollY;
            if (ry + rowH < listArea.y || ry > listArea.y + listArea.height) continue;

            Rectangle rowRect = { listArea.x + 2.0f, ry + 1.0f, listArea.width - 4.0f, rowH - 3.0f };
            Rectangle plusRect = { rowRect.x + rowRect.width - 26.0f, rowRect.y + 6.0f, 22.0f, 22.0f };
            bool isSelected = (idx == st.activeCatalogIndex) || (e.fullPathUtf8 == st.activeGlbPathUtf8);
            bool inLineup = std::find(st.lineupPathsUtf8.begin(), st.lineupPathsUtf8.end(), e.fullPathUtf8) != st.lineupPathsUtf8.end();
            bool hoverRow = CheckCollisionPointRec(mouse, rowRect) && CheckCollisionPointRec(mouse, listArea);
            bool hoverPlus = CheckCollisionPointRec(mouse, plusRect) && CheckCollisionPointRec(mouse, listArea);

            Color rBg = isSelected ? UiColors::RowSelected : (hoverRow ? UiColors::RowHover : Color{ 28, 34, 48, 220 });
            DrawRectangleRec(rowRect, rBg);
            DrawRectangleLinesEx(rowRect, 1.0f, isSelected ? UiColors::AccentCyan : (inLineup ? UiColors::AccentAmber : Color{ 44, 52, 72, 255 }));

            // Type badge
            DrawRectangle(static_cast<int>(rowRect.x + 5), static_cast<int>(rowRect.y + 8), 18, 18,
                          e.isChar ? Color{ 38, 108, 146, 255 } : Color{ 42, 114, 78, 255 });
            DrawText(e.isChar ? "C" : "P", static_cast<int>(rowRect.x + 10), static_cast<int>(rowRect.y + 11), 12, WHITE);

            // Title + sidecar badges
            DrawText(FitTextRight(e.name, static_cast<int>(rowRect.width - 62), 12).c_str(),
                     static_cast<int>(rowRect.x + 28), static_cast<int>(rowRect.y + 5), 12, UiColors::TextMain);

            std::string sub;
            if (!e.vfxSpecPathUtf8.empty()) sub += "[VFX] ";
            if (!e.sweepPathsUtf8.empty()) sub += "[SWP] ";
            if (!e.envfxPathUtf8.empty()) sub += "[ENV] ";
            if (sub.empty()) sub = TextFormat("%llu KB", static_cast<unsigned long long>(e.fileSizeKb));
            DrawText(FitTextRight(sub, static_cast<int>(rowRect.width - 62), 10).c_str(),
                     static_cast<int>(rowRect.x + 28), static_cast<int>(rowRect.y + 20), 10, UiColors::TextMuted);

            // + Lineup button
            DrawRectangleRec(plusRect, hoverPlus ? UiColors::BtnHover : (inLineup ? UiColors::BtnActive : UiColors::BtnNormal));
            DrawRectangleLinesEx(plusRect, 1.0f, inLineup ? UiColors::AccentAmber : UiColors::Border);
            DrawText("+", static_cast<int>(plusRect.x + 7), static_cast<int>(plusRect.y + 4), 14, UiColors::TextMain);

            if (hoverPlus && IsMouseButtonPressed(MOUSE_BUTTON_LEFT)) {
                act.addLineupIndex = static_cast<int>(idx);
            } else if (hoverRow && IsMouseButtonPressed(MOUSE_BUTTON_LEFT)) {
                act.selectCatalogIndex = static_cast<int>(idx);
            }
        }
        EndScissorMode();
    }

    // 4. Top Toolbar
    {
        Rectangle tb = GetToolbarRect(st, screenW);
        DrawRectangleRec(tb, UiColors::PanelBg);
        DrawRectangleLinesEx(tb, 1.0f, UiColors::Border);

        float x = tb.x + 8.0f;
        const float y = tb.y + 6.0f;
        const float h = 30.0f;

        if (DrawButton({ x, y, 66.0f, h }, "Files", st.showBrowser, false, 12)) st.showBrowser = !st.showBrowser;
        x += 71.0f;

        if (DrawButton({ x, y, 82.0f, h }, "Open Dir(O)", false, false, 12)) act.openFolder = true;
        x += 87.0f;

        if (DrawButton({ x, y, 54.0f, h }, "GLB..", false, false, 12)) act.openGlb = true;
        x += 59.0f;

        bool vfxOn = (st.vfxStyle != VfxStyleMode::Off);
        std::string vfxLbl = std::string("VFX:") + VfxStyleModeName(st.vfxStyle);
        if (DrawButton({ x, y, 94.0f, h }, vfxLbl.c_str(), vfxOn, false, 12)) {
            st.vfxStyle = CycleVfxStyle(st.vfxStyle);
            if (st.vfxStyle != VfxStyleMode::Off) st.lastNonOffStyle = st.vfxStyle;
        }
        x += 99.0f;

        bool arcOn = (st.arcanaSpell != ArcanaSpellMode::None);
        std::string arcLbl = std::string("Spell(M):") + ArcanaSpellModeName(st.arcanaSpell);
        if (DrawButton({ x, y, 122.0f, h }, arcLbl.c_str(), arcOn, true, 12)) {
            st.arcanaSpell = CycleArcanaSpell(st.arcanaSpell);
            act.arcanaSpellChanged = true;
        }
        x += 127.0f;

        if (DrawButton({ x, y, 82.0f, h }, st.outlineEnabled ? "Outline:ON" : "Outline:OFF", st.outlineEnabled, false, 12)) {
            st.outlineEnabled = !st.outlineEnabled;
        }
        x += 87.0f;

        std::string envLbl = std::string("Env:") + EnvFxPresetName(st.envFxPreset);
        if (DrawButton({ x, y, 112.0f, h }, envLbl.c_str(), st.envFxPreset != EnvFxPreset::None, false, 12)) {
            st.envFxPreset = CycleEnvFxPreset(st.envFxPreset);
        }
        x += 117.0f;

        if (DrawButton({ x, y, 66.0f, h }, "64px PiP", st.showPip, false, 12)) st.showPip = !st.showPip;
        x += 71.0f;

        std::string lineupLbl = st.lineupPathsUtf8.size() > 1
            ? TextFormat("Lineup(%zu)", st.lineupPathsUtf8.size())
            : "Lineup(1)";
        if (DrawButton({ x, y, 80.0f, h }, lineupLbl.c_str(), st.lineupPathsUtf8.size() > 1, true, 12)) {
            if (st.lineupPathsUtf8.size() > 1) act.clearLineup = true;
            else SetStudioToast(st, "Click [+] on browser items to compare 2-4 models");
        }
        x += 85.0f;

        if (DrawButton({ x, y, 76.0f, h }, "Shot(F12)", false, false, 12)) act.toggleScreenshot = true;
    }

    // 5. Status / Telemetry Pill (top-right under toolbar)
    {
        std::string activeName = st.activeGlbPathUtf8.empty()
            ? "No Asset Loaded"
            : std::filesystem::path(st.activeGlbPathUtf8).filename().string();
        std::string vfxSrc = st.lastUsedLiveFallback
            ? ("Live Bone (" + (st.lastLiveBoneName.empty() ? "auto" : st.lastLiveBoneName) + ")")
            : (st.lastActiveEvents.empty() ? "Idle / Ready" : st.lastActiveEvents[0]);
        std::string hud1 = TextFormat("%s  |  VFX DC:%d Cubes:%d  Env:%d  |  Yaw:%.0f Pitch:%.0f",
                                      activeName.c_str(), st.lastVfxDrawCalls, st.lastVfxCubes,
                                      st.lastEnvCubes, st.cam.yawDeg, st.cam.pitchDeg);
        int w1 = MeasureText(hud1.c_str(), 12) + 20;
        int hx = std::max(st.showBrowser ? kBrowserWidth + 10 : 10, screenW - w1 - 12);
        int hy = kToolbarHeight + 8;
        DrawRectangle(hx, hy, w1, 24, Color{ 16, 20, 28, 200 });
        DrawRectangleLines(hx, hy, w1, 24, UiColors::Border);
        DrawText(hud1.c_str(), hx + 10, hy + 6, 12, UiColors::TextMain);

        if ((!st.activeAssetIsStatic && st.vfxStyle != VfxStyleMode::Off) || st.arcanaSpell != ArcanaSpellMode::None) {
            std::string hud2 = (st.arcanaSpell != ArcanaSpellMode::None)
                ? (vfxSrc + "  |  AoE: " + ArcanaSpellAoeLabel(st.arcanaSpell) + (st.showArcanaTiles ? " [Tiles:T]" : " [Tiles:OFF]"))
                : ("VFX Source: " + vfxSrc);
            if (!st.lastWarning.empty()) hud2 += "  [" + st.lastWarning + "]";
            int w2 = MeasureText(hud2.c_str(), 11) + 18;
            int hx2 = std::max(st.showBrowser ? kBrowserWidth + 10 : 10, screenW - w2 - 12);
            DrawRectangle(hx2, hy + 28, w2, 20, Color{ 16, 20, 28, 190 });
            DrawText(hud2.c_str(), hx2 + 9, hy + 32, 11, st.lastWarning.empty() ? UiColors::AccentCyan : UiColors::AccentAmber);
        }
    }

    // 6. Bottom Playback / Inspector Bar
    {
        Rectangle bar = GetBottomBarRect(st, screenW, screenH);
        DrawRectangleRec(bar, UiColors::PanelBg);
        DrawRectangleLinesEx(bar, 1.0f, UiColors::Border);

        float x = 12.0f;
        const float yTop = bar.y + 8.0f;
        const float yBot = bar.y + 38.0f;

        if ((!st.activeAssetIsStatic && !st.activeClipNames.empty()) || st.arcanaSpell != ArcanaSpellMode::None) {
            if (DrawButton({ x, yTop, 74.0f, 24.0f }, st.playing ? "Pause" : "Play", st.playing, false, 12)) {
                st.playing = !st.playing;
            }
            x += 80.0f;
            if (DrawButton({ x, yTop, 26.0f, 24.0f }, "<", false, false, 12)) {
                st.playing = false;
                st.frame24 = std::max(0.0f, st.frame24 - 1.0f);
            }
            x += 30.0f;
            if (DrawButton({ x, yTop, 26.0f, 24.0f }, ">", false, false, 12)) {
                st.playing = false;
                st.frame24 = std::min(st.maxFrame24, st.frame24 + 1.0f);
            }
            x += 32.0f;
            if (DrawButton({ x, yTop, 52.0f, 24.0f }, "Loop", st.loopAnim, false, 12)) {
                st.loopAnim = !st.loopAnim;
            }
            x += 58.0f;
            std::string spdLbl = TextFormat("%.2gx", st.playbackSpeed);
            if (DrawButton({ x, yTop, 48.0f, 24.0f }, spdLbl.c_str(), false, false, 12)) {
                st.playbackSpeed = CyclePlaybackSpeed(st.playbackSpeed);
            }
            x += 54.0f;
            if (DrawButton({ x, yTop, 36.0f, 24.0f }, "HS", st.hitstopEnabled, true, 12)) {
                st.hitstopEnabled = !st.hitstopEnabled;
            }
            x += 44.0f;

            // Timeline scrubber
            float scrubW = std::max(120.0f, static_cast<float>(screenW) - x - 160.0f);
            Rectangle scrubRect = { x, yTop + 4.0f, scrubW, 16.0f };
            DrawRectangleRec(scrubRect, Color{ 14, 18, 26, 255 });
            DrawRectangleLinesEx(scrubRect, 1.0f, UiColors::Border);
            float frac = (st.maxFrame24 > 1e-4f) ? std::clamp(st.frame24 / st.maxFrame24, 0.0f, 1.0f) : 0.0f;
            DrawRectangle(static_cast<int>(scrubRect.x + 1), static_cast<int>(scrubRect.y + 1),
                          static_cast<int>((scrubRect.width - 2.0f) * frac), static_cast<int>(scrubRect.height - 2.0f),
                          UiColors::BtnActive);
            float knobX = scrubRect.x + frac * scrubRect.width;
            DrawRectangle(static_cast<int>(knobX - 3), static_cast<int>(scrubRect.y - 2), 6, 20, UiColors::AccentCyan);

            Vector2 m = GetMousePosition();
            if (CheckCollisionPointRec(m, scrubRect) && IsMouseButtonPressed(MOUSE_BUTTON_LEFT)) {
                st.scrubbingTimeline = true;
                st.playing = false;
            }
            if (st.scrubbingTimeline) {
                if (IsMouseButtonDown(MOUSE_BUTTON_LEFT)) {
                    float nf = std::clamp((m.x - scrubRect.x) / std::max(1.0f, scrubRect.width), 0.0f, 1.0f);
                    st.frame24 = nf * st.maxFrame24;
                } else {
                    st.scrubbingTimeline = false;
                }
            }

            std::string fLbl = TextFormat("f %.1f / %.1f", st.frame24, st.maxFrame24);
            DrawText(fLbl.c_str(), static_cast<int>(scrubRect.x + scrubRect.width + 12.0f), static_cast<int>(yTop + 6), 12, UiColors::TextMain);

            // Second row: Clip switcher + Camera preset buttons
            float cx = 12.0f;
            if (!st.activeClipNames.empty()) {
                if (DrawButton({ cx, yBot, 28.0f, 22.0f }, "[", false, false, 12)) act.clipDelta = -1;
                cx += 32.0f;
                std::string clipLbl = TextFormat("Clip %d/%zu: %s", st.activeClipIndex + 1, st.activeClipNames.size(), st.activeClipName.c_str());
                DrawRectangle(static_cast<int>(cx), static_cast<int>(yBot), 260, 22, Color{ 28, 34, 48, 255 });
                DrawRectangleLines(static_cast<int>(cx), static_cast<int>(yBot), 260, 22, UiColors::Border);
                DrawText(FitTextRight(clipLbl, 246, 12).c_str(), static_cast<int>(cx + 8), static_cast<int>(yBot + 5), 12, UiColors::AccentCyan);
                cx += 264.0f;
                if (DrawButton({ cx, yBot, 28.0f, 22.0f }, "]", false, false, 12)) act.clipDelta = +1;
                cx += 42.0f;
            } else if (st.arcanaSpell != ArcanaSpellMode::None) {
                std::string spLbl = std::string("Arcana: ") + ArcanaSpellModeName(st.arcanaSpell) + " (" + ArcanaSpellAoeLabel(st.arcanaSpell) + ")";
                DrawRectangle(static_cast<int>(cx), static_cast<int>(yBot), 310, 22, Color{ 28, 34, 48, 255 });
                DrawRectangleLines(static_cast<int>(cx), static_cast<int>(yBot), 310, 22, UiColors::AccentAmber);
                DrawText(FitTextRight(spLbl, 296, 12).c_str(), static_cast<int>(cx + 8), static_cast<int>(yBot + 5), 12, UiColors::AccentAmber);
                cx += 322.0f;
            }

            if (DrawButton({ cx, yBot, 72.0f, 22.0f }, "Reset (R)", false, false, 11)) act.resetCamera = true;
            cx += 78.0f;
            DrawText("Cam: [1]Quarter [2]Front [3]Side [4]Top  |  Orbit:LMB  Pan:RMB  Zoom:Wheel",
                     static_cast<int>(cx), static_cast<int>(yBot + 5), 11, UiColors::TextMuted);
        } else {
            Vector3 ext{
                st.activeBounds.max.x - st.activeBounds.min.x,
                st.activeBounds.max.y - st.activeBounds.min.y,
                st.activeBounds.max.z - st.activeBounds.min.z
            };
            std::string info = TextFormat("Static Asset / Map  |  Bounds: %.2fm x %.2fm x %.2fm  |  Outline [K]: %s  |  EnvFX [E]: %s",
                                          ext.x, ext.y, ext.z,
                                          st.outlineEnabled ? "ON" : "OFF",
                                          EnvFxPresetName(st.envFxPreset));
            DrawText(info.c_str(), 14, static_cast<int>(yTop + 4), 13, UiColors::TextMain);
            if (DrawButton({ 14.0f, yBot, 92.0f, 22.0f }, "Reset Cam (R)", false, false, 11)) act.resetCamera = true;
            DrawText("Cam: [1]Quarter [2]Front [3]Side [4]Top  |  Orbit:LMB  Pan:RMB  Zoom:Wheel  |  UI:[H]  Browser:[Tab]",
                     118, static_cast<int>(yBot + 5), 11, UiColors::TextMuted);
        }
    }

    // 7. Toast banner
    if (st.toastTimer > 0.0f && !st.toastText.empty()) {
        int tw = MeasureText(st.toastText.c_str(), 13) + 28;
        int tx = std::max(12, (screenW - tw) / 2);
        int ty = kToolbarHeight + 44;
        DrawRectangle(tx, ty, tw, 28, Color{ 20, 32, 48, 240 });
        DrawRectangleLines(tx, ty, tw, 28, UiColors::AccentCyan);
        DrawText(st.toastText.c_str(), tx + 14, ty + 7, 13, UiColors::TextMain);
    }
}

} // namespace studio
