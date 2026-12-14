#pragma once

#include "asset_browser.h"
#include "combat_vfx_runtime.h"
#include "envfx_runtime.h"
#include "render_pipeline.h"

#include <cstdint>
#include <string>
#include <vector>

namespace studio {

struct StudioAppState {
    AssetCatalog catalog;
    AssetCategory browserCategory = AssetCategory::All;
    std::string searchFilter;
    bool searchFocused = false;
    float browserScrollY = 0.0f;

    bool showBrowser = true;
    bool showUi = true;
    bool showPip = true;
    bool outlineEnabled = true;

    bool lineupMode = false;
    std::vector<std::string> lineupPathsUtf8;
    size_t activeCatalogIndex = static_cast<size_t>(-1);
    std::string activeGlbPathUtf8;
    std::string overrideSpecPathUtf8;
    std::string overrideSweepPathUtf8;

    int activeClipIndex = 0;
    float frame24 = 0.0f;
    float maxFrame24 = 24.0f;
    bool playing = true;
    bool loopAnim = true;
    float playbackSpeed = 1.0f;
    bool hitstopEnabled = true;
    float hitstopTimerSec = 0.0f;
    float hitstopAccumRealT = 0.0f;
    float lastHitstopTriggerFrame = -999.0f;

    VfxStyleMode vfxStyle = VfxStyleMode::Auto;
    VfxStyleMode lastNonOffStyle = VfxStyleMode::Auto;
    ArcanaSpellMode arcanaSpell = ArcanaSpellMode::None;
    bool showArcanaTiles = true;
    EnvFxPreset envFxPreset = EnvFxPreset::None;
    uint32_t seed = 42;

    OrbitCameraState cam;
    bool scrubbingTimeline = false;
    bool draggingOrbit = false;
    bool draggingPan = false;
    Vector2 lastMousePos{ 0.0f, 0.0f };

    std::string toastText;
    float toastTimer = 0.0f;

    // Frame telemetry for HUD
    int lastVfxDrawCalls = 0;
    int lastVfxCubes = 0;
    int lastEnvDrawCalls = 0;
    int lastEnvCubes = 0;
    std::vector<std::string> lastActiveEvents;
    bool lastUsedLiveFallback = false;
    std::string lastLiveBoneName;
    std::string lastWarning;
    BoundingBox activeBounds{};
    bool activeAssetIsStatic = false;
    std::vector<std::string> activeClipNames;
    std::string activeClipName;
};

struct StudioUiActions {
    bool openFolder = false;
    bool openGlb = false;
    bool toggleScreenshot = false;
    bool resetCamera = false;
    bool clearLineup = false;
    int selectCatalogIndex = -1;
    int addLineupIndex = -1;
    int clipDelta = 0;
    bool arcanaSpellChanged = false;
};

void SetStudioToast(StudioAppState& st, const std::string& msg, float seconds = 3.2f);

// Processes keyboard + mouse camera + UI interactions (called once per interactive frame).
StudioUiActions UpdateStudioInteractions(StudioAppState& st, int screenW, int screenH);

// Draws the 3D scene RT, 64px PiP card, and dark UI chrome onto the currently active 2D render target.
void DrawStudioViewportAndUi(
    StudioAppState& st,
    const StudioRenderer& renderer,
    int screenW,
    int screenH,
    StudioUiActions* outClickActions = nullptr);

} // namespace studio
