#include "asset_browser.h"
#include "combat_vfx_runtime.h"
#include "envfx_runtime.h"
#include "render_pipeline.h"
#include "studio_ui.h"
#include "win_platform.h"

#include "raylib.h"
#include "raymath.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

namespace fs = std::filesystem;

namespace {

using namespace studio;

struct CliOptions {
    std::string dirUtf8;
    std::string glbUtf8;
    std::vector<std::string> lineupUtf8;
    std::string clipArg;
    bool hasFrame = false;
    float frame24 = 0.0f;
    std::string specUtf8;
    std::string sweepUtf8;
    std::string vfxStyleStr;
    std::string arcanaStr;
    int arcanaTilesOverride = -1;
    std::string envfxStr;
    float envfxTimeSec = 0.65f;
    int outlineOverride = -1;
    int pipOverride = -1;
    int showUiOverride = -1;
    bool hasCamYaw = false;
    float camYaw = -45.0f;
    bool hasCamPitch = false;
    float camPitch = 20.0f;
    bool hasOrtho = false;
    float orthoSize = 2.60f;
    float hitstopRealT = 0.0f;
    uint32_t seed = 42;
    std::string outPngUtf8;
    std::string metricsOutUtf8;
};

std::string JsonEscape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 4);
    for (char c : s) {
        if (c == '"' || c == '\\') { out.push_back('\\'); out.push_back(c); }
        else if (c == '\n') out += "\\n";
        else if (c == '\r') out += "\\r";
        else out.push_back(c);
    }
    return out;
}

bool EndsWithLower(const std::string& s, const std::string& suffix) {
    if (s.size() < suffix.size()) return false;
    for (size_t i = 0; i < suffix.size(); ++i) {
        char a = static_cast<char>(std::tolower(static_cast<unsigned char>(s[s.size() - suffix.size() + i])));
        if (a != suffix[i]) return false;
    }
    return true;
}

std::vector<std::string> SplitCommaPaths(const std::string& s) {
    std::vector<std::string> out;
    std::stringstream ss(s);
    std::string item;
    while (std::getline(ss, item, ',')) {
        if (!item.empty()) out.push_back(item);
    }
    return out;
}

CliOptions ParseCli(const std::vector<std::string>& args) {
    CliOptions o{};
    for (size_t i = 1; i < args.size(); ++i) {
        const std::string& a = args[i];
        auto next = [&]() -> std::string { return (i + 1 < args.size()) ? args[++i] : ""; };

        if (a == "--dir") o.dirUtf8 = next();
        else if (a == "--glb") o.glbUtf8 = next();
        else if (a == "--lineup") {
            std::string v = next();
            for (const std::string& p : SplitCommaPaths(v)) o.lineupUtf8.push_back(p);
        }
        else if (a == "--clip" || a == "--clip-name") o.clipArg = next();
        else if (a == "--frame") { o.hasFrame = true; o.frame24 = static_cast<float>(std::atof(next().c_str())); }
        else if (a == "--vfx-spec" || a == "--spec") o.specUtf8 = next();
        else if (a == "--sweep") o.sweepUtf8 = next();
        else if (a == "--vfx-style" || a == "--style") o.vfxStyleStr = next();
        else if (a == "--arcana" || a == "--spell") o.arcanaStr = next();
        else if (a == "--arcana-tiles") o.arcanaTilesOverride = std::atoi(next().c_str());
        else if (a == "--envfx") o.envfxStr = next();
        else if (a == "--envfx-time") o.envfxTimeSec = static_cast<float>(std::atof(next().c_str()));
        else if (a == "--outline") o.outlineOverride = std::atoi(next().c_str());
        else if (a == "--pip") o.pipOverride = std::atoi(next().c_str());
        else if (a == "--show-ui") o.showUiOverride = std::atoi(next().c_str());
        else if (a == "--cam-yaw") { o.hasCamYaw = true; o.camYaw = static_cast<float>(std::atof(next().c_str())); }
        else if (a == "--cam-pitch") { o.hasCamPitch = true; o.camPitch = static_cast<float>(std::atof(next().c_str())); }
        else if (a == "--ortho") { o.hasOrtho = true; o.orthoSize = static_cast<float>(std::atof(next().c_str())); }
        else if (a == "--hitstop-real-t") o.hitstopRealT = static_cast<float>(std::atof(next().c_str()));
        else if (a == "--seed") o.seed = static_cast<uint32_t>(std::strtoul(next().c_str(), nullptr, 10));
        else if (a == "--out") o.outPngUtf8 = next();
        else if (a == "--metrics-out") o.metricsOutUtf8 = next();
        else if (a.rfind("--", 0) != 0) {
            // Positional drag-and-drop onto EXE icon
            if (IsDirectoryUtf8(a)) o.dirUtf8 = a;
            else if (EndsWithLower(a, ".glb")) o.glbUtf8 = a;
        }
    }
    return o;
}

void SelectActiveCatalogAsset(
    StudioAppState& st,
    StudioRenderer& renderer,
    size_t idx,
    bool resetCamera,
    int outlineOverride)
{
    if (idx >= st.catalog.entries.size()) return;
    const AssetEntry& e = st.catalog.entries[idx];
    LoadedGlbAsset* asset = renderer.GetOrLoadModel(e.fullPathUtf8);
    if (!asset) {
        SetStudioToast(st, "Failed to load GLB: " + e.name);
        return;
    }

    st.catalog.ConfirmAssetModelInfo(idx, !asset->isStatic);
    st.activeCatalogIndex = idx;
    st.activeGlbPathUtf8 = e.fullPathUtf8;
    st.lineupMode = false;
    st.lineupPathsUtf8 = { e.fullPathUtf8 };
    st.activeAssetIsStatic = asset->isStatic;
    st.activeBounds = asset->bindBounds;
    st.activeClipNames.clear();
    for (int i = 0; i < asset->animCount; ++i) {
        st.activeClipNames.emplace_back(asset->anims[i].name);
    }

    st.activeClipIndex = 0;
    st.activeClipName = st.activeClipNames.empty() ? "" : st.activeClipNames[0];
    st.frame24 = 0.0f;
    st.maxFrame24 = (!asset->isStatic && asset->animCount > 0)
        ? std::max(1.0f, (asset->anims[0].frameCount - 1) * 0.017f * 24.0f)
        : 24.0f;
    if (st.arcanaSpell != ArcanaSpellMode::None) {
        st.maxFrame24 = std::max(st.maxFrame24, 72.0f);
    }
    st.hitstopTimerSec = 0.0f;
    st.hitstopAccumRealT = 0.0f;
    st.lastHitstopTriggerFrame = -999.0f;

    if (outlineOverride >= 0) {
        st.outlineEnabled = (outlineOverride != 0);
    } else {
        st.outlineEnabled = !asset->isStatic;
    }

    if (!e.envfxPathUtf8.empty()) {
        const EnvFxSpec* esp = renderer.GetOrLoadEnvFxSpec(e.envfxPathUtf8);
        if (esp && esp->valid && esp->suggestedPreset != EnvFxPreset::None) {
            st.envFxPreset = esp->suggestedPreset;
        }
    }

    if (resetCamera) {
        st.cam.FrameBounds(st.activeBounds);
        st.cam.yawDeg = -45.0f;
        st.cam.pitchDeg = 20.0f;
    }
}

void ApplyClipSelection(StudioAppState& st, StudioRenderer& renderer, const std::string& clipArg) {
    LoadedGlbAsset* asset = renderer.GetOrLoadModel(st.activeGlbPathUtf8);
    if (!asset || asset->isStatic || asset->animCount <= 0) return;

    int chosen = 0;
    if (!clipArg.empty()) {
        bool allDigits = std::all_of(clipArg.begin(), clipArg.end(), [](unsigned char c) { return std::isdigit(c) != 0; });
        if (allDigits) {
            chosen = std::clamp(std::atoi(clipArg.c_str()), 0, asset->animCount - 1);
        } else {
            for (int i = 0; i < asset->animCount; ++i) {
                if (clipArg == asset->anims[i].name) {
                    chosen = i;
                    break;
                }
            }
        }
    }
    st.activeClipIndex = chosen;
    st.activeClipName = asset->anims[chosen].name;
    st.maxFrame24 = std::max(1.0f, (asset->anims[chosen].frameCount - 1) * 0.017f * 24.0f);
    if (st.arcanaSpell != ArcanaSpellMode::None) {
        st.maxFrame24 = std::max(st.maxFrame24, 72.0f);
    }
    st.frame24 = std::clamp(st.frame24, 0.0f, st.maxFrame24);
    st.hitstopTimerSec = 0.0f;
    st.hitstopAccumRealT = 0.0f;
    st.lastHitstopTriggerFrame = -999.0f;
}

void AddToLineup(StudioAppState& st, StudioRenderer& renderer, size_t idx) {
    if (idx >= st.catalog.entries.size()) return;
    const std::string& p = st.catalog.entries[idx].fullPathUtf8;
    if (!renderer.GetOrLoadModel(p)) return;

    if (st.lineupPathsUtf8.empty()) {
        SelectActiveCatalogAsset(st, renderer, idx, true, -1);
        return;
    }
    auto it = std::find(st.lineupPathsUtf8.begin(), st.lineupPathsUtf8.end(), p);
    if (it != st.lineupPathsUtf8.end()) {
        if (st.lineupPathsUtf8.size() > 1) {
            st.lineupPathsUtf8.erase(it);
        }
    } else {
        if (st.lineupPathsUtf8.size() >= 4) {
            SetStudioToast(st, "Lineup max 4 models reached");
            return;
        }
        st.lineupPathsUtf8.push_back(p);
    }
    st.lineupMode = (st.lineupPathsUtf8.size() > 1);
}

void FrameArcanaArena(OrbitCameraState& cam) {
    cam.target = { 0.0f, 1.25f, 0.0f };
    cam.orthoSize = 8.4f;
    cam.yawDeg = 26.565f;
    cam.pitchDeg = 29.0f;
}

std::vector<SceneActor> BuildSceneActorsAndPose(
    StudioAppState& st,
    StudioRenderer& renderer,
    BoundingBox& outCombinedBounds)
{
    std::vector<SceneActor> actors;
    std::vector<std::string> paths = st.lineupPathsUtf8;
    if (paths.empty() && !st.activeGlbPathUtf8.empty()) {
        paths.push_back(st.activeGlbPathUtf8);
    }
    if (paths.empty()) {
        outCombinedBounds = { { -0.5f, 0.0f, -0.5f }, { 0.5f, 1.0f, 0.5f } };
        return actors;
    }

    const float gap = 0.55f;
    float totalWidth = 0.0f;
    std::vector<LoadedGlbAsset*> assets;
    std::vector<float> widths;

    for (const std::string& p : paths) {
        LoadedGlbAsset* a = renderer.GetOrLoadModel(p);
        if (!a) continue;
        if (!a->isStatic && a->anims && a->animCount > 0) {
            int ci = (p == st.activeGlbPathUtf8) ? std::clamp(st.activeClipIndex, 0, a->animCount - 1) : 0;
            float clipDurSec = std::max(0.0f, (a->anims[ci].frameCount - 1) * 0.017f);
            float tSec = (p == st.activeGlbPathUtf8) ? std::min(st.frame24 / 24.0f, clipDurSec) : 0.0f;
            PoseModelAtTime(a->model, a->anims[ci], tSec);
        }
        float w = std::max(0.65f, a->bindBounds.max.x - a->bindBounds.min.x);
        assets.push_back(a);
        widths.push_back(w);
        totalWidth += w;
    }
    if (assets.empty()) {
        outCombinedBounds = { { -0.5f, 0.0f, -0.5f }, { 0.5f, 1.0f, 0.5f } };
        return actors;
    }
    totalWidth += gap * static_cast<float>(std::max<size_t>(0, assets.size() - 1));

    float cursorX = -0.5f * totalWidth;
    bool first = true;
    for (size_t i = 0; i < assets.size(); ++i) {
        const BoundingBox& b = assets[i]->bindBounds;
        float centerX = 0.5f * (b.min.x + b.max.x);
        float slotCenter = cursorX + 0.5f * widths[i];
        Vector3 off{
            (assets.size() == 1) ? 0.0f : (slotCenter - centerX),
            (assets.size() == 1 && !assets[i]->isStatic) ? 0.0f : -b.min.y,
            0.0f
        };
        float yawDeg = 0.0f;
        if (assets.size() == 1 && st.arcanaSpell != ArcanaSpellMode::None) {
            // Position caster right inside the ARCANA summon seal facing the (0,0,0) target zone.
            off = { -2.0f, assets[i]->isStatic ? -b.min.y : 0.0f, 3.0f };
            yawDeg = 146.31f;
        } else if (assets.size() == 1 && assets[i]->isStatic) {
            off.x = -centerX;
            off.z = -0.5f * (b.min.z + b.max.z);
        }

        BoundingBox wb{ Vector3Add(b.min, off), Vector3Add(b.max, off) };
        if (first) {
            outCombinedBounds = wb;
            first = false;
        } else {
            outCombinedBounds.min = Vector3Min(outCombinedBounds.min, wb.min);
            outCombinedBounds.max = Vector3Max(outCombinedBounds.max, wb.max);
        }
        actors.push_back({ assets[i]->pathUtf8, off, wb, yawDeg });
        cursorX += widths[i] + gap;
    }
    st.activeBounds = outCombinedBounds;
    return actors;
}

VfxEvalResult UpdateVfxAndEnvForFrame(
    StudioAppState& st,
    StudioRenderer& renderer,
    const BoundingBox& focusBounds,
    float envTimeSec)
{
    VfxEvalResult vres{};
    renderer.vfxBuckets.Clear();
    renderer.envBuckets.Clear();
    renderer.shaders.SetPointLight0({ 0, 0, 0 }, { 0, 0, 0 }, 0.0f, 1.0f);
    renderer.shaders.SetPointLight1({ 0, 0, 0 }, { 0, 0, 0 }, 0.0f, 1.0f);

    const AssetEntry* entry = (st.activeCatalogIndex < st.catalog.entries.size())
        ? &st.catalog.entries[st.activeCatalogIndex]
        : nullptr;

    LoadedGlbAsset* activeAsset = st.activeGlbPathUtf8.empty() ? nullptr : renderer.GetOrLoadModel(st.activeGlbPathUtf8);
    if (st.arcanaSpell != ArcanaSpellMode::None && st.lineupPathsUtf8.size() <= 1) {
        vres = EvaluateArcanaSpellVfx(st.arcanaSpell, st.frame24, { 0.0f, 0.0f, 0.0f }, 0, st.showArcanaTiles, renderer.vfxBuckets);
        if (vres.hasPointLight) {
            renderer.shaders.SetPointLight0(vres.pointLightPos, vres.pointLightCol, vres.pointLightPower, vres.pointLightRadius);
            renderer.shaders.SetPointLight1({ -1.64f, 1.56f, 2.84f }, vres.pointLightCol, vres.pointLightPower * 0.45f, 3.8f);
        }
        st.lastUsedLiveFallback = false;
        st.lastLiveBoneName.clear();
        st.lastWarning = vres.warning;
        st.lastActiveEvents = vres.activeEvents;
        st.lastVfxCubes = vres.cubeCount;
    } else if (activeAsset && !activeAsset->isStatic && st.lineupPathsUtf8.size() <= 1 && st.vfxStyle != VfxStyleMode::Off) {
        std::string specPath = !st.overrideSpecPathUtf8.empty()
            ? st.overrideSpecPathUtf8
            : (entry ? entry->vfxSpecPathUtf8 : "");
        const VfxSpec* spec = specPath.empty() ? nullptr : renderer.GetOrLoadVfxSpec(specPath);

        std::string sweepPath = !st.overrideSweepPathUtf8.empty()
            ? st.overrideSweepPathUtf8
            : st.catalog.FindSweepForClip(st.activeCatalogIndex, st.activeClipName);
        const SweepData* sweep = sweepPath.empty() ? nullptr : renderer.GetOrLoadSweep(sweepPath);
        if (!sweep) {
            sweep = renderer.GetOrExtractLiveSweep(*activeAsset, st.activeClipIndex);
        }

        // Re-pose to current frame after any live sweep sampling
        if (activeAsset->anims && activeAsset->animCount > 0) {
            int ci = std::clamp(st.activeClipIndex, 0, activeAsset->animCount - 1);
            PoseModelAtTime(activeAsset->model, activeAsset->anims[ci], st.frame24 / 24.0f);
        }

        VfxEvalParams vp{};
        vp.styleMode = st.vfxStyle;
        vp.guessedStyle = entry ? entry->guessedStyle : GuessCombatStyleFromText(activeAsset->displayName);
        vp.clipName = st.activeClipName;
        vp.frame24 = st.frame24;
        vp.hitstopRealT = st.hitstopAccumRealT;
        vp.hitstopEnabled = st.hitstopEnabled;
        vp.tailLodEnabled = true;
        vp.seed = st.seed;

        vres = EvaluateCombatVfx(spec, sweep, vp, renderer.vfxBuckets);
        if (vres.hasPointLight) {
            renderer.shaders.SetPointLight0(vres.pointLightPos, vres.pointLightCol, vres.pointLightPower, vres.pointLightRadius);
        }
        st.lastUsedLiveFallback = vres.usedLiveFallback;
        st.lastLiveBoneName = (sweep && sweep->isLiveExtracted) ? sweep->sourceBoneName : "";
        st.lastWarning = vres.warning;
        st.lastActiveEvents = vres.activeEvents;
        st.lastVfxCubes = vres.cubeCount;
    } else {
        st.lastUsedLiveFallback = false;
        st.lastLiveBoneName.clear();
        st.lastWarning.clear();
        st.lastActiveEvents.clear();
        st.lastVfxCubes = 0;
    }

    const EnvFxSpec* envSpec = (entry && !entry->envfxPathUtf8.empty())
        ? renderer.GetOrLoadEnvFxSpec(entry->envfxPathUtf8)
        : nullptr;
    EnvFxResult eres = BuildEnvFxParticles(st.envFxPreset, envSpec, focusBounds, envTimeSec, st.seed, renderer.envBuckets);
    if (eres.hasPointLight) {
        renderer.shaders.SetPointLight1(eres.pointLightPos, eres.pointLightCol, eres.pointLightPower, eres.pointLightRadius);
    }
    st.lastEnvCubes = eres.cubeCount;
    return vres;
}

void OpenFolderAndLoad(StudioAppState& st, StudioRenderer& renderer, const std::string& dirUtf8, bool persist) {
    if (dirUtf8.empty() || !IsDirectoryUtf8(dirUtf8)) return;
    if (!st.catalog.ScanDirectory(dirUtf8, 4)) {
        SetStudioToast(st, "Failed to scan folder");
        return;
    }
    if (persist) SaveLastDirUtf8(dirUtf8);

    if (st.catalog.entries.empty()) {
        st.activeCatalogIndex = static_cast<size_t>(-1);
        st.activeGlbPathUtf8.clear();
        st.lineupPathsUtf8.clear();
        SetStudioToast(st, "Opened folder (0 GLB files)");
        return;
    }

    size_t pick = 0;
    for (size_t i = 0; i < st.catalog.entries.size(); ++i) {
        if (st.catalog.entries[i].isChar) { pick = i; break; }
    }
    SelectActiveCatalogAsset(st, renderer, pick, true, -1);
    SetStudioToast(st, TextFormat("Loaded %zu GLBs", st.catalog.entries.size()));
}

std::string MakeTimestampShotPathUtf8() {
    std::string cfg = GetLastDirFilePathUtf8();
    fs::path shotDir = cfg.empty() ? fs::path(".") : (fs::path(Utf8ToWide(cfg)).parent_path() / L"shots");
    std::time_t now = std::time(nullptr);
    std::tm tmNow{};
    localtime_s(&tmNow, &now);
    char buf[64]{};
    std::snprintf(buf, sizeof(buf), "studio_shot_%04d%02d%02d_%02d%02d%02d.png",
                  tmNow.tm_year + 1900, tmNow.tm_mon + 1, tmNow.tm_mday,
                  tmNow.tm_hour, tmNow.tm_min, tmNow.tm_sec);
    return WideToUtf8((shotDir / buf).wstring());
}

} // namespace

int main(int argc, char** argv) {
    (void)argc;
    (void)argv;
    std::vector<std::string> args = GetCommandLineArgsUtf8();
    CliOptions cli = ParseCli(args);

    const bool headless = !cli.outPngUtf8.empty();
    const int initW = headless ? ((cli.showUiOverride == 1) ? 1440 : 1280) : 1440;
    const int initH = headless ? ((cli.showUiOverride == 1) ? 860 : 720) : 860;

    SetTraceLogLevel(LOG_WARNING);
    if (headless) {
        SetConfigFlags(FLAG_WINDOW_HIDDEN | FLAG_MSAA_4X_HINT);
    } else {
        SetConfigFlags(FLAG_WINDOW_RESIZABLE | FLAG_MSAA_4X_HINT);
    }
    InitWindow(initW, initH, "Voxel Studio Viewer");
    SetExitKey(0);
    SetTargetFPS(60);

    StudioRenderer renderer{};
    if (!renderer.Init(initW, initH)) {
        std::cerr << "[ERROR] Failed to initialize embedded Studio shaders.\n";
        CloseWindow();
        return 3;
    }

    StudioAppState st{};
    st.seed = cli.seed;
    st.overrideSpecPathUtf8 = cli.specUtf8;
    st.overrideSweepPathUtf8 = cli.sweepUtf8;
    if (!cli.vfxStyleStr.empty()) {
        st.vfxStyle = ParseVfxStyleMode(cli.vfxStyleStr);
        if (st.vfxStyle != VfxStyleMode::Off) st.lastNonOffStyle = st.vfxStyle;
    }
    if (!cli.arcanaStr.empty()) {
        st.arcanaSpell = ParseArcanaSpellMode(cli.arcanaStr);
    }
    if (cli.arcanaTilesOverride >= 0) {
        st.showArcanaTiles = (cli.arcanaTilesOverride != 0);
    }
    if (!cli.envfxStr.empty()) {
        st.envFxPreset = ParseEnvFxPreset(cli.envfxStr);
    }
    if (cli.pipOverride >= 0) st.showPip = (cli.pipOverride != 0);
    else st.showPip = !headless;
    if (cli.showUiOverride >= 0) st.showUi = (cli.showUiOverride != 0);
    else st.showUi = !headless;
    st.hitstopAccumRealT = cli.hitstopRealT;

    // Load initial folder/file/lineup
    if (!cli.dirUtf8.empty()) {
        OpenFolderAndLoad(st, renderer, cli.dirUtf8, !headless);
    } else if (!headless && cli.glbUtf8.empty() && cli.lineupUtf8.empty()) {
        std::string lastDir = LoadLastDirUtf8();
        if (!lastDir.empty()) {
            OpenFolderAndLoad(st, renderer, lastDir, false);
        }
    }

    if (!cli.lineupUtf8.empty()) {
        st.lineupPathsUtf8.clear();
        for (const std::string& lp : cli.lineupUtf8) {
            if (st.catalog.AddSingleFile(lp)) {
                size_t idx = st.catalog.entries.size() - 1;
                for (size_t i = 0; i < st.catalog.entries.size(); ++i) {
                    if (st.catalog.entries[i].fullPathUtf8 == lp) { idx = i; break; }
                }
                AddToLineup(st, renderer, idx);
            }
        }
        if (!st.lineupPathsUtf8.empty()) {
            st.activeGlbPathUtf8 = st.lineupPathsUtf8.front();
        }
        BoundingBox cb{};
        BuildSceneActorsAndPose(st, renderer, cb);
        st.cam.FrameBounds(cb);
    } else if (!cli.glbUtf8.empty()) {
        if (st.catalog.AddSingleFile(cli.glbUtf8)) {
            size_t pick = 0;
            for (size_t i = 0; i < st.catalog.entries.size(); ++i) {
                if (st.catalog.entries[i].fullPathUtf8 == cli.glbUtf8) { pick = i; break; }
            }
            SelectActiveCatalogAsset(st, renderer, pick, true, cli.outlineOverride);
        }
    }

    if (cli.outlineOverride >= 0) st.outlineEnabled = (cli.outlineOverride != 0);
    if (!cli.clipArg.empty()) ApplyClipSelection(st, renderer, cli.clipArg);
    if (st.arcanaSpell != ArcanaSpellMode::None) {
        st.maxFrame24 = std::max(st.maxFrame24, 72.0f);
        FrameArcanaArena(st.cam);
    }
    if (cli.hasFrame) st.frame24 = std::clamp(cli.frame24, 0.0f, std::max(0.0f, st.maxFrame24));
    if (cli.hasCamYaw) st.cam.yawDeg = cli.camYaw;
    if (cli.hasCamPitch) st.cam.pitchDeg = cli.camPitch;
    if (cli.hasOrtho) st.cam.orthoSize = cli.orthoSize;

    if (headless) {
        const int canvasX = (st.showUi && st.showBrowser) ? 276 : 0;
        const int canvasY = st.showUi ? 42 : 0;
        const int canvasW = std::max(64, initW - canvasX);
        const int canvasH = std::max(64, initH - canvasY - (st.showUi ? 70 : 0));
        renderer.EnsureRenderTargets(canvasW, canvasH);
        st.toastTimer = 0.0f;

        BoundingBox cb{};
        std::vector<SceneActor> actors = BuildSceneActorsAndPose(st, renderer, cb);
        if (!cli.lineupUtf8.empty()) st.cam.FrameBounds(cb);
        if (cli.hasCamYaw) st.cam.yawDeg = cli.camYaw;
        if (cli.hasCamPitch) st.cam.pitchDeg = cli.camPitch;

        VfxEvalResult vres = UpdateVfxAndEnvForFrame(st, renderer, cb, cli.envfxTimeSec);
        int vdc = 0, edc = 0;
        const bool drawVfxFlag = (st.vfxStyle != VfxStyleMode::Off) || (st.arcanaSpell != ArcanaSpellMode::None);
        if (!cli.metricsOutUtf8.empty()) {
            RenderFrameMetrics m = renderer.CaptureAndMeasure(
                actors, st.cam, st.outlineEnabled, vres.activePalette,
                drawVfxFlag, (st.envFxPreset != EnvFxPreset::None));
            st.lastVfxDrawCalls = m.vfxDrawCalls;
            st.lastEnvDrawCalls = m.envDrawCalls;

            bool budgetOk = (m.vfxDrawCalls <= vres.budgetMaxDrawCalls) &&
                            (m.vfxCubeCount <= vres.budgetMaxCubes) &&
                            (m.charOcclusionRatio <= vres.budgetMaxCharOcclusion) &&
                            (m.spuriousVfxInkPx == 0);
            std::ostringstream js;
            js << std::fixed << std::setprecision(6);
            js << "{\n"
               << "  \"clip\": \"" << JsonEscape(st.activeClipName) << "\",\n"
               << "  \"frame_24\": " << st.frame24 << ",\n"
               << "  \"vfx_draw_calls\": " << m.vfxDrawCalls << ",\n"
               << "  \"vfx_cube_count\": " << m.vfxCubeCount << ",\n"
               << "  \"env_draw_calls\": " << m.envDrawCalls << ",\n"
               << "  \"env_cube_count\": " << m.envCubeCount << ",\n"
               << "  \"frame_ms\": " << m.frameMs << ",\n"
               << "  \"used_live_fallback\": " << (vres.usedLiveFallback ? "true" : "false") << ",\n"
               << "  \"warning\": \"" << JsonEscape(vres.warning) << "\",\n"
               << "  \"char_occlusion_ratio\": " << m.charOcclusionRatio << ",\n"
               << "  \"vfx_screen_coverage\": " << m.vfxScreenCoverage << ",\n"
               << "  \"spurious_vfx_ink_px\": " << m.spuriousVfxInkPx << ",\n"
               << "  \"budget_ok\": " << (budgetOk ? "true" : "false") << "\n"
               << "}\n";
            fs::path mp(Utf8ToWide(cli.metricsOutUtf8));
            if (!mp.parent_path().empty()) {
                std::error_code ec;
                fs::create_directories(mp.parent_path(), ec);
            }
            std::ofstream ofs(mp, std::ios::binary);
            ofs << js.str();
        } else {
            renderer.RenderScene(
                actors, st.cam, st.outlineEnabled, vres.activePalette,
                drawVfxFlag, (st.envFxPreset != EnvFxPreset::None),
                st.showPip, vdc, edc);
            st.lastVfxDrawCalls = vdc;
            st.lastEnvDrawCalls = edc;
        }

        bool saved = false;
        if (st.showUi || st.showPip) {
            RenderTexture2D comp = LoadRenderTexture(initW, initH);
            SetTextureFilter(comp.texture, TEXTURE_FILTER_POINT);
            BeginTextureMode(comp);
            ClearBackground({ 20, 24, 34, 255 });
            DrawStudioViewportAndUi(st, renderer, initW, initH, nullptr);
            EndTextureMode();
            saved = renderer.ExportTexturePngUtf8(comp, cli.outPngUtf8);
            UnloadRenderTexture(comp);
        } else {
            saved = renderer.ExportScenePngUtf8(cli.outPngUtf8);
        }

        std::cout << "[STUDIO_CAPTURE] out=" << cli.outPngUtf8
                  << " saved=" << (saved ? 1 : 0)
                  << " vfx_dc=" << st.lastVfxDrawCalls
                  << " vfx_cubes=" << st.lastVfxCubes
                  << " env_dc=" << st.lastEnvDrawCalls
                  << " env_cubes=" << st.lastEnvCubes
                  << " live_fallback=" << (st.lastUsedLiveFallback ? 1 : 0) << "\n";

        renderer.UnloadAll();
        CloseWindow();
        return saved ? 0 : 4;
    }

    // Interactive loop
    double envClock = 0.0;
    while (!WindowShouldClose()) {
        const float dt = std::min(GetFrameTime(), 0.05f);
        envClock += static_cast<double>(dt);

        const int curW = std::max(320, GetScreenWidth());
        const int curH = std::max(240, GetScreenHeight());
        const int canvasX = (st.showUi && st.showBrowser) ? 276 : 0;
        const int canvasY = st.showUi ? 42 : 0;
        const int canvasW = std::max(64, curW - canvasX);
        const int canvasH = std::max(64, curH - canvasY - (st.showUi ? 70 : 0));
        renderer.EnsureRenderTargets(canvasW, canvasH);

        // Drag & Drop support (folders, .glb, .vfx.json, .sweep.json, .envfx.json)
        if (IsFileDropped()) {
            FilePathList dropped = LoadDroppedFiles();
            for (unsigned int i = 0; i < dropped.count; ++i) {
                std::string p(dropped.paths[i]);
                if (IsDirectoryUtf8(p)) {
                    OpenFolderAndLoad(st, renderer, p, true);
                } else if (EndsWithLower(p, ".glb")) {
                    if (st.catalog.rootDirUtf8.empty()) {
                        fs::path parent = fs::path(Utf8ToWide(p)).parent_path();
                        if (!parent.empty()) st.catalog.ScanDirectory(WideToUtf8(parent.wstring()), 4);
                    }
                    if (st.catalog.AddSingleFile(p)) {
                        size_t pick = 0;
                        for (size_t k = 0; k < st.catalog.entries.size(); ++k) {
                            if (st.catalog.entries[k].fullPathUtf8 == p) { pick = k; break; }
                        }
                        SelectActiveCatalogAsset(st, renderer, pick, true, -1);
                        SetStudioToast(st, "Loaded GLB: " + st.catalog.entries[pick].name);
                    }
                } else if (EndsWithLower(p, ".vfx.json")) {
                    st.overrideSpecPathUtf8 = p;
                    SetStudioToast(st, "Loaded VFX spec");
                } else if (EndsWithLower(p, ".sweep.json")) {
                    st.overrideSweepPathUtf8 = p;
                    SetStudioToast(st, "Loaded Sweep JSON");
                } else if (EndsWithLower(p, ".envfx.json")) {
                    const EnvFxSpec* esp = renderer.GetOrLoadEnvFxSpec(p);
                    if (esp && esp->valid && esp->suggestedPreset != EnvFxPreset::None) {
                        st.envFxPreset = esp->suggestedPreset;
                        SetStudioToast(st, std::string("EnvFX: ") + EnvFxPresetName(st.envFxPreset));
                    }
                }
            }
            UnloadDroppedFiles(dropped);
        }

        StudioUiActions keyAct = UpdateStudioInteractions(st, curW, curH);

        // Playback advance + hitstop pulse
        if (st.playing && (!st.activeAssetIsStatic || st.arcanaSpell != ArcanaSpellMode::None) && st.maxFrame24 > 0.0f) {
            if (st.hitstopTimerSec > 0.0f && st.arcanaSpell == ArcanaSpellMode::None) {
                st.hitstopTimerSec = std::max(0.0f, st.hitstopTimerSec - dt);
                st.hitstopAccumRealT += dt;
            } else {
                float prevF = st.frame24;
                st.frame24 += dt * 24.0f * st.playbackSpeed;
                if (st.frame24 > st.maxFrame24) {
                    if (st.loopAnim) {
                        st.frame24 = std::fmod(st.frame24, st.maxFrame24);
                        st.lastHitstopTriggerFrame = -999.0f;
                    } else {
                        st.frame24 = st.maxFrame24;
                        st.playing = false;
                    }
                }
                if (st.hitstopEnabled && st.vfxStyle != VfxStyleMode::Off && st.arcanaSpell == ArcanaSpellMode::None) {
                    LoadedGlbAsset* activeAsset = st.activeGlbPathUtf8.empty() ? nullptr : renderer.GetOrLoadModel(st.activeGlbPathUtf8);
                    if (activeAsset) {
                        const SweepData* sw = renderer.GetOrExtractLiveSweep(*activeAsset, st.activeClipIndex);
                        if (sw && sw->peakSpeed >= 3.2f &&
                            prevF < sw->peakFrame24 && st.frame24 >= sw->peakFrame24 &&
                            std::abs(st.lastHitstopTriggerFrame - sw->peakFrame24) > 2.0f) {
                            st.frame24 = sw->peakFrame24;
                            st.hitstopTimerSec = 0.085f;
                            st.hitstopAccumRealT = 0.0f;
                            st.lastHitstopTriggerFrame = sw->peakFrame24;
                        }
                    }
                }
            }
        }

        BoundingBox cb{};
        std::vector<SceneActor> actors = BuildSceneActorsAndPose(st, renderer, cb);
        VfxEvalResult vres = UpdateVfxAndEnvForFrame(st, renderer, cb, static_cast<float>(envClock));
        int vdc = 0, edc = 0;
        const bool drawVfxLive = (st.vfxStyle != VfxStyleMode::Off) || (st.arcanaSpell != ArcanaSpellMode::None);
        renderer.RenderScene(
            actors, st.cam, st.outlineEnabled, vres.activePalette,
            drawVfxLive, (st.envFxPreset != EnvFxPreset::None),
            st.showPip, vdc, edc);
        st.lastVfxDrawCalls = vdc;
        st.lastEnvDrawCalls = edc;

        StudioUiActions clickAct{};
        BeginDrawing();
        ClearBackground({ 20, 24, 34, 255 });
        DrawStudioViewportAndUi(st, renderer, curW, curH, &clickAct);
        EndDrawing();

        // Merge keyboard + UI click actions
        StudioUiActions merged = keyAct;
        if (clickAct.openFolder) merged.openFolder = true;
        if (clickAct.openGlb) merged.openGlb = true;
        if (clickAct.toggleScreenshot) merged.toggleScreenshot = true;
        if (clickAct.resetCamera) merged.resetCamera = true;
        if (clickAct.clearLineup) merged.clearLineup = true;
        if (clickAct.selectCatalogIndex >= 0) merged.selectCatalogIndex = clickAct.selectCatalogIndex;
        if (clickAct.addLineupIndex >= 0) merged.addLineupIndex = clickAct.addLineupIndex;
        if (clickAct.clipDelta != 0) merged.clipDelta = clickAct.clipDelta;
        if (clickAct.arcanaSpellChanged) merged.arcanaSpellChanged = true;

        if (merged.openFolder) {
            std::string picked = PickFolderDialogUtf8(st.catalog.rootDirUtf8);
            if (!picked.empty()) OpenFolderAndLoad(st, renderer, picked, true);
        }
        if (merged.openGlb) {
            std::string picked = OpenGlbFileDialogUtf8(st.catalog.rootDirUtf8);
            if (!picked.empty() && st.catalog.AddSingleFile(picked)) {
                size_t pick = 0;
                for (size_t k = 0; k < st.catalog.entries.size(); ++k) {
                    if (st.catalog.entries[k].fullPathUtf8 == picked) { pick = k; break; }
                }
                SelectActiveCatalogAsset(st, renderer, pick, true, -1);
            }
        }
        if (merged.selectCatalogIndex >= 0) {
            SelectActiveCatalogAsset(st, renderer, static_cast<size_t>(merged.selectCatalogIndex), true, -1);
        }
        if (merged.addLineupIndex >= 0) {
            AddToLineup(st, renderer, static_cast<size_t>(merged.addLineupIndex));
            BoundingBox lcb{};
            BuildSceneActorsAndPose(st, renderer, lcb);
            st.cam.FrameBounds(lcb);
        }
        if (merged.clearLineup && !st.activeGlbPathUtf8.empty()) {
            st.lineupPathsUtf8 = { st.activeGlbPathUtf8 };
            st.lineupMode = false;
            BoundingBox lcb{};
            BuildSceneActorsAndPose(st, renderer, lcb);
            st.cam.FrameBounds(lcb);
        }
        if (merged.clipDelta != 0 && !st.activeClipNames.empty()) {
            int n = static_cast<int>(st.activeClipNames.size());
            int nextIdx = (st.activeClipIndex + merged.clipDelta + n) % n;
            ApplyClipSelection(st, renderer, std::to_string(nextIdx));
        }
        if (merged.arcanaSpellChanged) {
            st.frame24 = 0.0f;
            st.playing = true;
            st.hitstopTimerSec = 0.0f;
            st.lastHitstopTriggerFrame = -999.0f;
            if (st.arcanaSpell != ArcanaSpellMode::None) {
                // Auto-select Mage_HeavySpell if loaded character has it for exact 27f/28.25f sync!
                for (size_t ci = 0; ci < st.activeClipNames.size(); ++ci) {
                    if (st.activeClipNames[ci] == "Mage_HeavySpell") {
                        ApplyClipSelection(st, renderer, "Mage_HeavySpell");
                        break;
                    }
                }
                st.maxFrame24 = std::max(st.maxFrame24, 72.0f);
                FrameArcanaArena(st.cam);
                SetStudioToast(st, std::string("Arcana Spell: ") + ArcanaSpellModeName(st.arcanaSpell) + " (" + ArcanaSpellAoeLabel(st.arcanaSpell) + ")");
            } else {
                LoadedGlbAsset* a = st.activeGlbPathUtf8.empty() ? nullptr : renderer.GetOrLoadModel(st.activeGlbPathUtf8);
                if (a && !a->isStatic && a->animCount > 0) {
                    int ci = std::clamp(st.activeClipIndex, 0, a->animCount - 1);
                    st.maxFrame24 = std::max(1.0f, (a->anims[ci].frameCount - 1) * 0.017f * 24.0f);
                } else {
                    st.maxFrame24 = 24.0f;
                }
                BoundingBox rcb{};
                BuildSceneActorsAndPose(st, renderer, rcb);
                st.cam.FrameBounds(rcb);
                st.cam.yawDeg = -45.0f;
                st.cam.pitchDeg = 20.0f;
                SetStudioToast(st, "Arcana Spell: Off");
            }
        }
        if (merged.resetCamera) {
            if (st.arcanaSpell != ArcanaSpellMode::None) {
                FrameArcanaArena(st.cam);
            } else {
                st.cam.FrameBounds(cb);
                st.cam.yawDeg = -45.0f;
                st.cam.pitchDeg = 20.0f;
            }
        }
        if (merged.toggleScreenshot) {
            std::string shotPath = MakeTimestampShotPathUtf8();
            if (renderer.ExportScenePngUtf8(shotPath)) {
                SetStudioToast(st, "Saved Shot: " + fs::path(Utf8ToWide(shotPath)).filename().string());
            } else {
                SetStudioToast(st, "Failed to save screenshot");
            }
        }
    }

    renderer.UnloadAll();
    CloseWindow();
    return 0;
}
