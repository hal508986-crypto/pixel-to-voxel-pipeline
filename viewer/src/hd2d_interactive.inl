// P4 対話プレビュー（--interactive）。hd2d_scene_viewer.cpp の namespace hd2d 内から取り込む断片。
// P4Renderer（影・instanced 地形・バッチ深度スプライト／3D GLB・接地影・VFX・DoF・整数拡大・HUD）を
// そのまま毎フレーム呼び、最終 1280x720 FBO を可視ウィンドウへ表示する。従来の撮影経路は変更しない。
//
// 変更が重い設定（描画方式・解像度・影モード）は P4Renderer を作り直す。Stage（アトラス・リグ・地形）は保持する。

namespace {

constexpr int clipSlotCount = 4;
constexpr const char *clipSlotLabel[clipSlotCount] = {"Idle", "Walk", "Attack 1", "Attack 2"};

// スロットごとの候補クリップ名（キャラクターごとに最初に存在したものを使う）。
const std::array<std::vector<std::string>, clipSlotCount> &clipCandidates() {
    static const std::array<std::vector<std::string>, clipSlotCount> table = {{
        {"Idle"}, {"Walk", "Hop"}, {"IaiSlash", "SpearThrust", "Hop", "Attack"},
        {"FlameSlash", "SpearGuard", "Tackle", "Spit"}}};
    return table;
}

int resolveClipSlot(const Sheet &sheet, int slot) {
    for (const auto &name : clipCandidates()[size_t(slot)])
        for (size_t i = 0; i < sheet.clips.size(); ++i) if (sheet.clips[i].name == name) return int(i);
    return slot % int(sheet.clips.size());
}

int directionFor(const Stage &stage, float bodyYaw) {
    const double relative = std::fmod(std::fmod(double(stage.yaw) - bodyYaw, 360.0) + 360.0, 360.0);
    return static_cast<int>(std::lround(relative / 45.0)) % 8;
}

std::string nextShadowMode(const std::string &mode) {
    if (mode == "contact") return "both";
    if (mode == "both") return "proxy";
    if (mode == "proxy") return "none";
    return "contact";
}

struct LiveStatus {
    std::string gpu;
    bool showHud = true, showHelp = true, paused = false;
    int clipSlot = 0, facing = 0;
    bool orbit = false;
    double fps = 0, frameMs = 0;
    std::string clipNames;
};

// 最終 1280x720 FBO に半透明パネル（状態＋キー凡例）を 1px 単位で描く。
void liveOverlay(P4Renderer &r, const Settings &s, const LiveStatus &st) {
    BeginTextureMode(r.output.view());
    rlDisableDepthTest();
    rlDisableBackfaceCulling();
    glEnable(GL_BLEND);
    rlSetBlendFactorsSeparate(RL_SRC_ALPHA, RL_ONE_MINUS_SRC_ALPHA, RL_ONE, RL_ONE, RL_FUNC_ADD, RL_FUNC_ADD);
    BeginBlendMode(BLEND_CUSTOM_SEPARATE);
    const Color gold{232, 196, 104, 255}, text{236, 236, 246, 255}, dim{150, 160, 190, 255};
    const auto onOff = [](bool v) { return v ? "ON" : "OFF"; };
    std::vector<std::string> lines = {
        "GPU    " + st.gpu,
        "FPS    " + std::to_string(int(std::lround(st.fps))) + "  (" +
            std::to_string(std::lround(st.frameMs * 10) / 10.0).substr(0, 4) + " ms)   VSYNC " + onOff(s.vsync),
        std::string("MODE   ") + (r.sprites ? "SPRITE (depth-sprite)" : "3D (direct GLB)") + "   RES " + s.resolution,
        "SHADOW " + s.shadow + "   DoF " + onOff(s.dof) + "   SNAP " + onOff(s.cameraSnap) + "   VFX " + onOff(s.vfx),
        std::string("LIGHT  orbit ") + onOff(st.orbit) + "   FACING " + (st.facing >= 0 ? "+" : "") + std::to_string(st.facing) + " deg",
        std::string("CLIP   ") + clipSlotLabel[st.clipSlot] + " (" + st.clipNames + ")  " + (st.paused ? "PAUSED" : "PLAY"),
    };
    const int lineH = 13, panelW = 392, x0 = 10;
    int y = 44;
    DrawRectangle(x0 - 4, y - 4, panelW, int(lines.size()) * lineH + 8, Color{12, 10, 22, 190});
    for (const auto &line : lines) { DrawText(line.c_str(), x0, y, 10, text); y += lineH; }
    y += 10;
    if (st.showHelp) {
        const std::vector<std::string> help = {
            "M sprite/3D   R mixed/lowres   F DoF      H shadow mode",
            "G cam snap    V VFX            L orbit light",
            "Q/E rotate facing 45deg        C cycle clip",
            "WASD/arrows pan (Shift = fast) Space pause  [ ] step",
            "U hide HUD    Tab or / help    Esc quit",
        };
        DrawRectangle(x0 - 4, y - 4, panelW, int(help.size()) * lineH + 8, Color{12, 10, 22, 170});
        for (const auto &line : help) { DrawText(line.c_str(), x0, y, 10, dim); y += lineH; }
    } else {
        DrawText("Tab: help", x0, y, 10, gold);
    }
    EndBlendMode();
    EndTextureMode();
}

}  // namespace

void runInteractive(const Settings &requested) {
    Window window;  // 非表示 64x64 で GL コンテキストとファイル読み込みコールバックを用意し、後で可視化する
    SetTraceLogLevel(LOG_ERROR);
    glDisable(GL_DITHER);
    Settings live = requested;
    SetWindowState(FLAG_WINDOW_RESIZABLE);
    SetWindowSize(finalWidth, finalHeight);
    SetWindowTitle("HD-2D Pixel-to-Voxel Live Preview");
    const int mw = GetMonitorWidth(GetCurrentMonitor()), mh = GetMonitorHeight(GetCurrentMonitor());
    if (mw > 0 && mh > 0) SetWindowPosition(std::max(0, (mw - finalWidth) / 2), std::max(0, (mh - finalHeight) / 2 - 20));
    ClearWindowState(FLAG_WINDOW_HIDDEN);
    setSwapInterval(live.vsync ? 1 : 0);
    SetTargetFPS(live.vsync ? 60 : 0);

    const auto spec = JsonReader(readText(live.spec)).parse();
    Stage stage(spec, fs::absolute(live.spec).parent_path());
    LiveStatus status;
    status.gpu = reinterpret_cast<const char *>(glGetString(GL_RENDERER));

    std::unique_ptr<P4Renderer> renderer;
    const auto build = [&]() {
        renderer.reset();
        renderer = std::make_unique<P4Renderer>(stage, live);
        renderer->followSun = true;
    };
    build();

    const auto applyClip = [&]() {
        std::string names;
        std::set<std::string> listed;
        for (auto &body : stage.bodies) {
            body.clip = resolveClipSlot(*body.sheet, status.clipSlot);
            const auto &name = body.sheet->clips[size_t(body.clip)].name;
            if (listed.insert(name).second) names += (names.empty() ? "" : "/") + name;
        }
        status.clipNames = names;
    };
    applyClip();
    const auto rotate = [&](float degrees) {
        for (auto &body : stage.bodies) {
            body.yaw += degrees;
            body.direction = directionFor(stage, body.yaw);
        }
        status.facing = ((status.facing + int(degrees)) % 360 + 360) % 360;
        if (status.facing > 180) status.facing -= 360;
    };

    double animTime = live.animTime, orbitAngle = 0;
    Vector2 offset = live.cameraOffset;
    int frame = 0;
    double fpsAverage = 0, renderMs = 0, presentMs = 0;
    std::vector<Color> finalPixels;
    while (!WindowShouldClose()) {
        const double dt = std::min(0.1, double(GetFrameTime()));
        // 自動スモーク用の擬似キー入力（--smoke-keys）は、そのフレームだけ押されたことにする。
        const char scripted = size_t(frame) < live.smokeKeys.size() ? live.smokeKeys[size_t(frame)] : '\0';
        const auto pressed = [&](int key, char letter) { return IsKeyPressed(key) || scripted == letter; };
        bool rebuild = false;
        if (pressed(KEY_M, 'M')) { live.render = live.render == "sprite" ? "3d" : "sprite"; rebuild = true; }
        if (pressed(KEY_R, 'R')) { live.resolution = live.resolution == "mixed_res" ? "full_lowres" : "mixed_res"; rebuild = true; }
        if (pressed(KEY_H, 'H')) { live.shadow = nextShadowMode(live.shadow); rebuild = true; }
        if (pressed(KEY_F, 'F')) live.dof = !live.dof;
        if (pressed(KEY_G, 'G')) live.cameraSnap = !live.cameraSnap;
        if (pressed(KEY_V, 'V')) live.vfx = !live.vfx;
        if (pressed(KEY_L, 'L')) status.orbit = !status.orbit;
        if (pressed(KEY_Q, 'Q')) rotate(-45.0f);
        if (pressed(KEY_E, 'E')) rotate(45.0f);
        if (pressed(KEY_C, 'C')) { status.clipSlot = (status.clipSlot + 1) % clipSlotCount; applyClip(); }
        if (pressed(KEY_SPACE, ' ')) status.paused = !status.paused;
        if (status.paused) {
            if (pressed(KEY_LEFT_BRACKET, '[')) animTime = std::max(0.0, animTime - 1.0 / 12.0);
            if (pressed(KEY_RIGHT_BRACKET, ']')) animTime += 1.0 / 12.0;
        }
        if (pressed(KEY_U, 'U')) { status.showHud = !status.showHud; live.ui = status.showHud; }
        if (IsKeyPressed(KEY_TAB) || IsKeyPressed(KEY_SLASH) || scripted == '?') status.showHelp = !status.showHelp;
        if (rebuild) {
            const auto begin = std::chrono::steady_clock::now();
            build();
            if (live.autoCloseFrames > 0)
                std::cout << "REBUILD_MS: " << std::chrono::duration<double, std::milli>(
                    std::chrono::steady_clock::now() - begin).count() << " (" << live.render << ' ' << live.resolution
                          << ' ' << live.shadow << ")\n";
        }

        // 論理画素単位のパン（カメラの右・上方向）。Shift で 3 倍速。
        const float pan = float((IsKeyDown(KEY_LEFT_SHIFT) || IsKeyDown(KEY_RIGHT_SHIFT) ? 660.0 : 220.0) * dt);
        if (IsKeyDown(KEY_W) || IsKeyDown(KEY_UP)) offset.y -= pan;
        if (IsKeyDown(KEY_S) || IsKeyDown(KEY_DOWN)) offset.y += pan;
        if (IsKeyDown(KEY_A) || IsKeyDown(KEY_LEFT)) offset.x -= pan;
        if (IsKeyDown(KEY_D) || IsKeyDown(KEY_RIGHT)) offset.x += pan;
        offset.x = std::clamp(offset.x, -1800.0f, 1800.0f);
        offset.y = std::clamp(offset.y, -1800.0f, 1800.0f);

        if (!status.paused) animTime += dt;
        orbitAngle += dt * 1.1;
        renderer->orbitOn = status.orbit;
        renderer->orbitAngle = orbitAngle;
        fpsAverage = fpsAverage == 0 ? dt : fpsAverage * 0.9 + dt * 0.1;
        status.fps = fpsAverage > 0 ? 1.0 / fpsAverage : 0;
        status.frameMs = fpsAverage * 1000.0;

        const auto renderBegin = std::chrono::steady_clock::now();
        {
            const PassState state(renderer->gl);
            renderer->renderFrame(animTime, offset);
            if (status.showHud) liveOverlay(*renderer, live, status);
            if (live.autoCloseFrames > 0 && frame + 1 == live.autoCloseFrames && !live.out.empty()) {
                finalPixels.assign(size_t(finalWidth) * finalHeight, Color{});
                renderer->readFinal(finalPixels);
                flipRows(finalPixels, finalWidth, finalHeight);
            }
        }

        if (live.autoCloseFrames > 0) glFinish();  // スモーク時だけ描画と表示の所要時間を分けて測る
        const auto presentBegin = std::chrono::steady_clock::now();
        // 最終 FBO をウィンドウへ（縦横比維持・最近傍）。FBO は下原点なので縦を反転して描く。
        const Texture2D shown{renderer->output.color, finalWidth, finalHeight, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8};
        const float sw = float(GetScreenWidth()), sh = float(GetScreenHeight());
        const float scale = std::min(sw / finalWidth, sh / finalHeight);
        const Rectangle target{(sw - finalWidth * scale) * 0.5f, (sh - finalHeight * scale) * 0.5f,
                               finalWidth * scale, finalHeight * scale};
        BeginDrawing();
        ClearBackground(BLACK);
        DrawTexturePro(shown, {0, 0, float(finalWidth), -float(finalHeight)}, target, {0, 0}, 0, WHITE);
        EndDrawing();
        renderMs += std::chrono::duration<double, std::milli>(presentBegin - renderBegin).count();
        presentMs += std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - presentBegin).count();

        ++frame;
        if (live.autoCloseFrames > 0 && frame >= live.autoCloseFrames) break;
    }
    if (!finalPixels.empty()) exportPng(live.out, finalPixels);
    if (live.autoCloseFrames > 0) {
        std::cout << "INTERACTIVE_OK frames=" << frame << " fps=" << status.fps << " gpu=" << status.gpu
                  << " render=" << live.render << " resolution=" << live.resolution << " shadow=" << live.shadow
                  << " clips=" << status.clipNames << " monitor_hz=" << GetMonitorRefreshRate(GetCurrentMonitor())
                  << " avg_render_ms=" << renderMs / std::max(1, frame)
                  << " avg_present_ms=" << presentMs / std::max(1, frame) << '\n';
    }
    renderer.reset();
}
