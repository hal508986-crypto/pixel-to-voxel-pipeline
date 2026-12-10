#pragma once

#include "frame_pacing.h"
#include "hd2d_frame_stats.h"
#include "raylib.h"
#include "sysinfo.h"

#include <algorithm>
#include <array>
#include <charconv>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <locale>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <thread>
#include <unordered_set>
#include <vector>

namespace envfx {

struct Options {
    bool enabled = false, noHud = false, bench = false, vsync = false, weatherOff = false;
    double fixedTime = -1.0;
    float windSpeed = 4.0f, windYaw = 25.0f;
    bool windSpeedSpecified = false, windYawSpecified = false;
    bool windAB = false;
    bool modeSpecified = false;
    float captureOrthoEnd = 0.0f;
    bool capturePanEndSpecified = false;
    std::array<float, 3> capturePanEnd{};
    std::string quality = "medium", mode = "persistent";
    int warmup = 120, frames = 600;
    std::filesystem::path jsonPath, csvPath;
    std::filesystem::path chestScript, captureDir = "outputs/envfx/capture";
    std::string chestPath = "static_cache";
    int captureFrames = 0;
    double captureFps = 60, captureStart = 0;
    uint32_t sceneSeed = 1337;
    // E5b-0: フレーム時間の切り分けと、ブロック交互計測。
    bool outline = false;       // ベンチ専用: 現行の輪郭線合成（--out 経路の実装）を各フレームに加える参考計測。製品の描画は変えない。
    bool passes = false;        // パス別 GPU タイマー（タイムスタンプ）を使う。
    bool finish = false;        // 各フレームの最後に glFinish して、フレーム時間を直列化する。
    bool abbaSame = false;      // A/A テスト（条件 B も A と同じ設定にする）。
    int maxInflight = 3;        // ベンチの既定は 3。0 = 無制限、1〜3 は fence で同時処理中のフレーム数を N 以下にする（検品の実測: 1 は悪化、2 と 3 は停止 0）。
    int targetFps = 0;          // ベンチ専用の FPS 上限。0 = なし。raylib の待ちは EndDrawing の中で行われるので cpu_swap に含まれる。
    int abbaBlocks = 0;         // >0 でブロック交互計測。1 ブロック = ABBA または BAAB の 4 区間。
    int segmentFrames = 600, discardFrames = 60;
    std::filesystem::path tracePath;

    bool LegacyChestPath() const { return (!enabled && chestScript.empty()) || chestPath == "legacy"; }

    bool Parse(const std::string& flag, int& i, int argc, char** argv) {
        auto value = [&]() -> std::string_view {
            if (++i >= argc || std::string_view(argv[i]).substr(0, 2) == "--")
                throw std::invalid_argument(flag + " requires a value");
            return argv[i];
        };
        const auto invalid = [&]() { return std::invalid_argument("invalid value for " + flag); };
        const auto number = [&]() {
            const auto input = value();
            int n = 0;
            const auto parsed = std::from_chars(input.data(), input.data() + input.size(), n);
            if (parsed.ec != std::errc{} || parsed.ptr != input.data() + input.size() || n < 0)
                throw invalid();
            return n;
        };
        if (flag == "--no-hud") noHud = true;
        else if (flag == "--weather-off") weatherOff = true;
        else if (flag == "--envfx-bench") bench = true;
        else if (flag == "--bench-wind-ab") windAB = true;
        else if (flag == "--capture-pan-end") {
            std::string input(value());
            std::replace(input.begin(), input.end(), ',', ' ');
            std::istringstream values(input);
            if (!(values >> capturePanEnd[0] >> capturePanEnd[1] >> capturePanEnd[2]) ||
                !std::isfinite(capturePanEnd[0]) || !std::isfinite(capturePanEnd[1]) || !std::isfinite(capturePanEnd[2]))
                throw invalid();
            std::string extra;
            if (values >> extra) throw invalid();
            capturePanEndSpecified = true;
        }
        else if (flag == "--wind-speed" || flag == "--wind-dir" || flag == "--capture-ortho-end") {
            const auto input = value();
            const bool speed = flag == "--wind-speed";
            const bool ortho = flag == "--capture-ortho-end";
            auto& dest = speed ? windSpeed : ortho ? captureOrthoEnd : windYaw;
            const auto parsed = std::from_chars(input.data(), input.data() + input.size(), dest);
            const float limit = speed ? 8.0f : 360.0f;
            if (parsed.ec != std::errc{} || parsed.ptr != input.data() + input.size() ||
                input.find_first_of("nNiI") != std::string_view::npos ||
                !(dest >= (speed ? 0.0f : ortho ? 0.1f : -limit) && dest <= limit)) throw invalid();
            if (speed) windSpeedSpecified = true;
            else if (!ortho) windYawSpecified = true;
        }
        else if (flag == "--envfx" || flag == "--bench-vsync") {
            const auto input = value();
            if (input != "0" && input != "1") throw invalid();
            (flag == "--envfx" ? enabled : vsync) = input == "1";
        } else if (flag == "--envfx-time") {
            const auto input = value();
            const auto parsed = std::from_chars(input.data(), input.data() + input.size(), fixedTime);
            if (parsed.ec != std::errc{} || parsed.ptr != input.data() + input.size() ||
                !std::isfinite(fixedTime) || (fixedTime < 0 && fixedTime != -1))
                throw invalid();
        } else if (flag == "--chest-path") {
            chestPath = value();
            if (chestPath != "legacy" && chestPath != "static_cache") throw invalid();
        } else if (flag == "--chest-script") chestScript = value();
        else if (flag == "--capture-seq") {
            captureFrames = number();
            if (captureFrames == 0) throw invalid();
        } else if (flag == "--capture-fps" || flag == "--capture-start") {
            const auto input = value();
            auto& dest = flag == "--capture-fps" ? captureFps : captureStart;
            const auto parsed = std::from_chars(input.data(), input.data() + input.size(), dest);
            if (parsed.ec != std::errc{} || parsed.ptr != input.data() + input.size() ||
                !std::isfinite(dest) || dest < 0 || (flag == "--capture-fps" && dest == 0)) throw invalid();
        } else if (flag == "--out-dir") captureDir = value();
        else if (flag == "--envfx-seed") {
            const auto input = value();
            const auto parsed = std::from_chars(input.data(), input.data() + input.size(), sceneSeed);
            if (parsed.ec != std::errc{} || parsed.ptr != input.data() + input.size()) throw invalid();
        } else if (flag == "--envfx-quality") {
            quality = value();
            if (quality != "low" && quality != "medium" && quality != "high") throw invalid();
        } else if (flag == "--bench-mode") {
            mode = value();
            if (mode != "persistent" && mode != "face_cull" && mode != "full_fx") throw invalid();
            modeSpecified = true;
        } else if (flag == "--bench-finish") finish = true;
        else if (flag == "--bench-aa") abbaSame = true;
        else if (flag == "--bench-outline") outline = true;
        else if (flag == "--bench-passes") {
            const auto input = value();
            if (input != "0" && input != "1") throw invalid();
            passes = input == "1";
        } else if (flag == "--bench-max-inflight") {
            maxInflight = number();
            if (maxInflight > 3) throw invalid();
        } else if (flag == "--bench-target-fps") {
            targetFps = number();
            if (targetFps > 1000) throw invalid();
        }
        else if (flag == "--bench-abba") abbaBlocks = number();
        else if (flag == "--bench-segment-frames") segmentFrames = number();
        else if (flag == "--bench-discard") discardFrames = number();
        else if (flag == "--bench-trace") tracePath = value();
        else if (flag == "--bench-warmup") warmup = number();
        else if (flag == "--bench-frames") {
            frames = number();
            if (frames == 0) throw invalid();
        } else if (flag == "--bench-json") jsonPath = value();
        else if (flag == "--bench-csv") csvPath = value();
        else return false;
        return true;
    }
};

// ABBA 計測の区間番号（0 始まり）から条件を決める純関数。偶数ブロックは ABBA、奇数ブロックは BAAB。
// ベンチのループがこれを使い、トレースの cond 列と JSON の abba_order に実際の割り当てが出る（Python 側のテストが照合する）。
inline char AbbaCondition(long long segment) {
    const int k = static_cast<int>(segment % 4);
    const bool evenBlock = (segment / 4) % 2 == 0;
    return ((k == 0 || k == 3) == evenBlock) ? 'A' : 'B';
}

inline int SetBenchVsync(bool enabled) {
    const auto set = reinterpret_cast<int (__stdcall*)(int)>(FindViewerGlProc("wglSwapIntervalEXT"));
    const auto get = reinterpret_cast<int (__stdcall*)()>(FindViewerGlProc("wglGetSwapIntervalEXT"));
    const bool applied = set && set(enabled ? 1 : 0);
    const int actual = get ? get() : -1;
    if ((!applied && actual == -1) || (actual >= 0 && actual != static_cast<int>(enabled)))
        std::cerr << "[ENVFX WARNING] Requested VSync interval could not be confirmed\n";
    return actual >= 0 ? actual : (applied ? static_cast<int>(enabled) : -1);
}

// 現在の swap interval を取得するだけ（設定はしない）。取得できなければ -1。計測の妥当性の記録用（E5b-P 検品 C4）。
inline int QuerySwapInterval() {
    const auto get = reinterpret_cast<int (__stdcall*)()>(FindViewerGlProc("wglGetSwapIntervalEXT"));
    return get ? get() : -1;
}

class GpuTimer {
public:
    static constexpr int Delay = 12;  // 計測終了後に余分に回すフレーム数（報告値）
    static constexpr int Slots = 128; // iGPU のコマンドキューは結果到着が 30 フレーム超遅れるため十分に確保する

    GpuTimer() {
        const auto gen = Proc<void (__stdcall*)(int, unsigned*)>("glGenQueries");
        submitted.fill(-1);
        if (gen && destroy && begin && end && available && result) gen(Slots, ids.data());
    }
    ~GpuTimer() { if (Supported()) destroy(Slots, ids.data()); }
    GpuTimer(const GpuTimer&) = delete;
    GpuTimer& operator=(const GpuTimer&) = delete;

    bool Supported() const { return ids[0] != 0; }

    void Collect(long long frame) {
        for (size_t slot = 0; slot < submitted.size(); ++slot) {
            if (submitted[slot] < 0) continue;
            int ready = 0;
            available(ids[slot], 0x8867, &ready); // GL_QUERY_RESULT_AVAILABLE
            if (ready) {
                unsigned long long ns = 0;
                result(ids[slot], 0x8866, &ns); // GL_QUERY_RESULT
                samples.push_back(static_cast<double>(ns) / 1.0e6);
                byFrame.emplace_back(submitted[slot], samples.back());
                if (split) alternating[submitted[slot] % 2].push_back(samples.back());
                maxDelay = std::max(maxDelay, frame - submitted[slot]);
                submitted[slot] = -1;
            }
        }
    }

    // 計測区間の終了後に、未回収の結果が揃うまで待つ（描画ループの外なので計測値には影響しない）。
    void Drain(long long frame) {
        if (!Supported()) return;
        for (int attempt = 0; attempt < 2000 && Pending() > 0; ++attempt) {
            Collect(frame);
            if (Pending() > 0) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
    }

    void BeginFrame(long long frame, bool measure) {
        if (!Supported()) return;
        Collect(frame);
        // 結果待ちのスロットは保持し、測定をスキップする。同期して再利用しない。
        if (!measure) return;
        const auto free = std::find(submitted.begin(), submitted.end(), -1LL);
        if (free == submitted.end()) { ++skipped; return; }
        const auto slot = static_cast<size_t>(free - submitted.begin());
        *free = frame;
        begin(TimeElapsed, ids[slot]);
        active = true;
    }

    void EndFrame() {
        if (!active) return;
        end(TimeElapsed);
        active = false;
    }

    size_t Pending() const {
        return std::count_if(submitted.begin(), submitted.end(), [](long long frame) { return frame >= 0; });
    }

    // 投入したフレーム番号が最も古い未回収クエリのフレーム（なければ -1）。同時処理中のフレーム数の推定に使う。
    long long OldestPending() const {
        long long oldest = -1;
        for (const auto frame : submitted) if (frame >= 0 && (oldest < 0 || frame < oldest)) oldest = frame;
        return oldest;
    }

    std::vector<double> samples;
    std::vector<std::pair<long long, double>> byFrame; // (投入フレーム, GPU ms)。ブロックへの帰属に使う。
    bool split = false;
    std::array<std::vector<double>, 2> alternating;
    long long maxDelay = 0, skipped = 0;

private:
    template<typename T>
    static T Proc(const char* name) { return reinterpret_cast<T>(FindViewerGlProc(name)); }

    static constexpr unsigned TimeElapsed = 0x88BF;
    std::array<unsigned, Slots> ids{};
    std::array<long long, Slots> submitted;
    bool active = false;
    using DeleteQueries = void (__stdcall*)(int, const unsigned*);
    const DeleteQueries destroy = Proc<DeleteQueries>("glDeleteQueries");
    void (__stdcall* const begin)(unsigned, unsigned) = Proc<void (__stdcall*)(unsigned, unsigned)>("glBeginQuery");
    void (__stdcall* const end)(unsigned) = Proc<void (__stdcall*)(unsigned)>("glEndQuery");
    void (__stdcall* const available)(unsigned, unsigned, int*) = Proc<void (__stdcall*)(unsigned, unsigned, int*)>("glGetQueryObjectiv");
    void (__stdcall* const result)(unsigned, unsigned, unsigned long long*) =
        Proc<void (__stdcall*)(unsigned, unsigned, unsigned long long*)>("glGetQueryObjectui64v");
};

struct DrawCounts {
    int shadow = 0, opaque = 0, envfx = 0, rigged = 0, postprocess = 0;
    int magmaFar = 0; // envfx の内数。
    int waterFar = 0;
    int chestStatic = 0, chestDynamic = 0, particles = 0, duplicateDraws = 0;
    int outlineMask = 0, outlineFilter = 0; // E5b-O: 輪郭線のマスク描画とフィルタ描画の draw call 数（モードが off なら 0）
    int Total() const { return shadow + opaque + envfx + rigged + postprocess + chestStatic + chestDynamic + particles + outlineMask + outlineFilter; }
};

struct MemoryEstimate {
    uint64_t cpu = 0, mesh = 0, texture = 0, instance = 0;
    std::unordered_set<unsigned> textures;

    void AddTexture(Texture textureInfo) {
        if (!textureInfo.id || !textures.insert(textureInfo.id).second) return;
        for (int mip = 0; mip < textureInfo.mipmaps; ++mip) {
            texture += GetPixelDataSize(textureInfo.width, textureInfo.height, textureInfo.format);
            textureInfo.width = std::max(1, textureInfo.width / 2);
            textureInfo.height = std::max(1, textureInfo.height / 2);
        }
    }

    void AddModel(const Model& model) {
        cpu += sizeof(Mesh) * model.meshCount + sizeof(int) * model.meshCount;
        cpu += (sizeof(Material) + sizeof(MaterialMap) * 12) * model.materialCount;
        cpu += (sizeof(BoneInfo) + sizeof(Transform)) * model.boneCount;
        for (int i = 0; i < model.meshCount; ++i) {
            const Mesh& m = model.meshes[i];
            const uint64_t stride = (m.vertices ? 12 : 0) + (m.texcoords ? 8 : 0) + (m.texcoords2 ? 8 : 0)
                + (m.normals ? 12 : 0) + (m.tangents ? 16 : 0) + (m.colors ? 4 : 0)
                + (m.boneIds ? 4 : 0) + (m.boneWeights ? 16 : 0);
            const uint64_t geometry = m.vertexCount * stride + (m.indices ? 6ull * m.triangleCount : 0);
            mesh += geometry;
            cpu += geometry + uint64_t(m.boneCount) * sizeof(Matrix)
                + uint64_t(m.vertexCount) * ((m.animVertices ? 12 : 0) + (m.animNormals ? 12 : 0));
        }
        for (int i = 0; i < model.materialCount; ++i)
            for (int map = MATERIAL_MAP_ALBEDO; map <= MATERIAL_MAP_BRDF; ++map)
                AddTexture(model.materials[i].maps[map].texture);
    }
};

using Clock = std::chrono::steady_clock;
inline double ElapsedMs(Clock::time_point since) {
    return std::chrono::duration<double, std::milli>(Clock::now() - since).count();
}

// 描画パスの区分（scripts/envfx_bench_stats.py の PASS_NAMES と同じ順序）。
enum PassId { PassShadow = 0, PassTerrain, PassVegetation, PassUnits, PassVfx, PassPost, PassFinal,
              PassOutlineMask, PassOutlineFilter, PassCount };
inline constexpr const char* PassNames[PassCount] = {"shadow", "terrain", "vegetation", "units", "vfx", "post", "final", "outline_mask", "outline_filter"};

// パス境界に GL_TIMESTAMP を打ち、境界間の時間をパスへ加算する。
// 全体の GL_TIME_ELAPSED（GpuTimer）とは別の仕組みなので、両者の一致が計測の妥当性の確認になる。
// 描画順は変えない。drawStaticBatches のようにカテゴリが混在する区間は、切り替わる境界にだけ打つ。
class PassTimer {
public:
    static constexpr int MaxMarks = 96; // 1 フレームあたりの境界数の上限
    static constexpr int Ring = 64;     // 同時に保持するフレーム数

    PassTimer() {
        const auto gen = Proc<void (__stdcall*)(int, unsigned*)>("glGenQueries");
        const auto bits = Proc<void (__stdcall*)(unsigned, unsigned, int*)>("glGetQueryiv");
        if (bits) bits(0x8E28, 0x8864, &counterBits); // GL_TIMESTAMP, GL_QUERY_COUNTER_BITS
        frames.fill(-1);
        if (gen && counter && available && result && counterBits > 0) gen(Ring * MaxMarks, ids.data());
    }
    ~PassTimer() {
        const auto destroy = Proc<void (__stdcall*)(int, const unsigned*)>("glDeleteQueries");
        if (Supported() && destroy) destroy(Ring * MaxMarks, ids.data());
    }
    PassTimer(const PassTimer&) = delete;
    PassTimer& operator=(const PassTimer&) = delete;

    bool Supported() const { return ids[0] != 0; }

    void BeginFrame(long long frame, bool measure) {
        active = false;
        if (!Supported()) return;
        Collect();
        if (!measure) return;
        const auto free = std::find(frames.begin(), frames.end(), -1LL);
        if (free == frames.end()) { ++skipped; return; }
        slot = static_cast<int>(free - frames.begin());
        *free = frame;
        marks = 0;
        current = -1;
        active = true;
        Mark(-1);
    }

    // 区間 [前の境界, 今] を pass に加算する。pass < 0 は計測の起点。
    void Mark(int pass) {
        if (!active) return;
        if (marks >= MaxMarks) { ++overflow; return; } // 超過分は次に受理された境界の区間へ入る（個数を報告する）
        counter(ids[slot * MaxMarks + marks], 0x8E28);
        tags[slot][marks] = pass;
        ++marks;
        counts[slot] = marks;
    }
    // 連続して同じ区間に属する描画のカテゴリ切り替え。カテゴリが変わった時点で前のカテゴリを閉じる。
    void Enter(int pass) {
        if (!active) return;
        if (current >= 0 && current != pass) Mark(current);
        current = pass;
    }
    void Close() {
        if (!active || current < 0) return;
        Mark(current);
        current = -1;
    }
    void Done(int pass) { Close(); Mark(pass); }

    void Drain() {
        for (int attempt = 0; attempt < 2000 && Pending() > 0; ++attempt) {
            Collect();
            if (Pending() > 0) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
    }
    size_t Pending() const {
        return std::count_if(frames.begin(), frames.end(), [](long long f) { return f >= 0; });
    }

    struct Entry { long long frame; std::array<double, PassCount> ms; double startMs; };
    std::vector<Entry> results;
    int counterBits = 0;
    long long skipped = 0, overflow = 0;

private:
    template<typename T>
    static T Proc(const char* name) { return reinterpret_cast<T>(FindViewerGlProc(name)); }

    void Collect() {
        for (int s = 0; s < Ring; ++s) {
            if (frames[s] < 0 || (active && s == slot)) continue;
            const int last = counts[s] - 1;
            if (last < 1) { frames[s] = -1; continue; }
            int ready = 0;
            available(ids[s * MaxMarks + last], 0x8867, &ready);
            if (!ready) continue;
            Entry entry{frames[s], {}, 0.0};
            unsigned long long previous = 0;
            for (int i = 0; i <= last; ++i) {
                unsigned long long ns = 0;
                result(ids[s * MaxMarks + i], 0x8866, &ns);
                if (i == 0) entry.startMs = static_cast<double>(ns) / 1.0e6;
                if (i > 0 && tags[s][i] >= 0) entry.ms[tags[s][i]] += static_cast<double>(ns - previous) / 1.0e6;
                previous = ns;
            }
            results.push_back(entry);
            frames[s] = -1;
        }
    }

    std::array<unsigned, Ring * MaxMarks> ids{};
    std::array<long long, Ring> frames;
    std::array<int, Ring> counts{};
    std::array<std::array<int, MaxMarks>, Ring> tags{};
    int slot = 0, marks = 0, current = -1;
    bool active = false;
    void (__stdcall* const counter)(unsigned, unsigned) = Proc<void (__stdcall*)(unsigned, unsigned)>("glQueryCounter");
    void (__stdcall* const available)(unsigned, unsigned, int*) = Proc<void (__stdcall*)(unsigned, unsigned, int*)>("glGetQueryObjectiv");
    void (__stdcall* const result)(unsigned, unsigned, unsigned long long*) =
        Proc<void (__stdcall*)(unsigned, unsigned, unsigned long long*)>("glGetQueryObjectui64v");
};

// ベンチ中だけ有効になるグローバル。キャプチャや対話の経路では nullptr のままなので、描画結果と負荷は変わらない。
inline PassTimer* gPassTimer = nullptr;
inline void PassEnter(int pass) { if (gPassTimer) gPassTimer->Enter(pass); }
inline void PassClose() { if (gPassTimer) gPassTimer->Close(); }
inline void PassDone(int pass) { if (gPassTimer) gPassTimer->Done(pass); }

// CPU 側の区間（ms）。drawStaticBatches 内のカリングと VBO 更新を、呼び出し側の区間とは別に積算する。
// windCalc / windUpload: E5b-1 の風の CPU 計算（インスタンスごと）と、風 VBO の更新。main / shadow の区間の内数（cull・vboUpdate とは別に積算する）。
struct CpuSections { double cull = 0, vboUpdate = 0, windCalc = 0, windUpload = 0; };
inline CpuSections* gCpuSections = nullptr;

// 同時に処理中のフレーム数の制限（fence）と、フレーム末尾の glFinish。待ち時間は呼び出し側が区間として記録する。
// 製品の対話ループとベンチが共通で使う（E5b-P）。fence の位置と待ち方は N3（fence の完了報告の遅れ）の切り分け用に選べる。
class FrameLimiter {
public:
    FrameLimiter(int maxInflight, bool finish, pacing::FencePos pos = pacing::FencePos::After,
                 pacing::FenceWait waitMode = pacing::FenceWait::Block)
        : limit(maxInflight), finishEach(finish), position(pos), mode(waitMode) {}
    ~FrameLimiter() { for (auto* sync : fences) if (del) del(sync); }
    bool Supported() const { return fence && wait && del; }

    // pos == Before のとき、SwapBuffers（EndDrawing）の直前に呼ぶ。描画コマンドを出し終えた時点に fence を置く。
    void BeforeSwap() {
        if (finishEach || limit <= 0 || !Supported() || position != pacing::FencePos::Before) return;
        fences.push_back(fence(0x9117, 0)); // GL_SYNC_GPU_COMMANDS_COMPLETE
        placedBeforeSwap = true;
    }

    // EndDrawing の後に呼ぶ。待った時間（ms）を返す。
    double EndOfFrame() {
        const auto start = Clock::now();
        if (finishEach) {
            WaitGpuFinish();
        } else if (limit > 0 && Supported()) {
            if (!placedBeforeSwap) fences.push_back(fence(0x9117, 0));
            placedBeforeSwap = false;
            while (static_cast<int>(fences.size()) > limit) {
                WaitOne(fences.front());
                del(fences.front());
                fences.erase(fences.begin());
            }
        }
        return ElapsedMs(start);
    }

    int InflightNow() const { return static_cast<int>(fences.size()); }

private:
    static constexpr unsigned FlushBit = 1u;           // GL_SYNC_FLUSH_COMMANDS_BIT
    static constexpr unsigned TimeoutExpired = 0x911B; // GL_TIMEOUT_EXPIRED
    static constexpr unsigned WaitFailed = 0x911D;     // GL_WAIT_FAILED

    void WaitOne(void* sync) {
        constexpr unsigned long long TimeoutNs = 2'000'000'000ULL;
        if (mode == pacing::FenceWait::Block) { wait(sync, FlushBit, TimeoutNs); return; }
        // スピン / ポーリング: 最初の 1 回でコマンドを flush し、以後はタイムアウト 0 で完了を確かめる。
        unsigned status = wait(sync, FlushBit, 0);
        const auto began = Clock::now();
        while (status == TimeoutExpired && ElapsedMs(began) < 2000.0) {
            if (mode == pacing::FenceWait::Poll) std::this_thread::sleep_for(std::chrono::microseconds(200));
            status = wait(sync, 0, 0);
        }
        (void)WaitFailed;
    }

    template<typename T>
    static T Proc(const char* name) { return reinterpret_cast<T>(FindViewerGlProc(name)); }
    int limit;
    bool finishEach;
    pacing::FencePos position;
    pacing::FenceWait mode;
    bool placedBeforeSwap = false;
    std::vector<void*> fences;
    void* (__stdcall* const fence)(unsigned, unsigned) = Proc<void* (__stdcall*)(unsigned, unsigned)>("glFenceSync");
    unsigned (__stdcall* const wait)(void*, unsigned, unsigned long long) =
        Proc<unsigned (__stdcall*)(void*, unsigned, unsigned long long)>("glClientWaitSync");
    void (__stdcall* const del)(void*) = Proc<void (__stdcall*)(void*)>("glDeleteSync");
};

inline std::string JsonString(std::string_view value) {
    std::string escaped = "\"";
    constexpr char hex[] = "0123456789abcdef";
    for (unsigned char c : value) {
        if (c == '"' || c == '\\') { escaped += '\\'; escaped += char(c); }
        else if (c < 32) { escaped += "\\u00"; escaped += hex[c >> 4]; escaped += hex[c & 15]; }
        else escaped += char(c);
    }
    return escaped + '"';
}

struct Report {
    struct Field {
        std::string name, value;
        bool quoted = false;
    };
    using Fields = std::vector<Field>;
    Fields top;
    std::vector<std::pair<std::string, Fields>> groups;

    template<class T>
    static std::string Num(T value) {
        std::ostringstream out;
        out.imbue(std::locale::classic());
        out << std::setprecision(10) << value;
        return out.str();
    }

    static Fields Stats(const std::vector<double>& samples) {
        const auto s = hd2d::summarize(samples);
        return {{"samples", Num(samples.size())}, {"avg", Num(s.avg)}, {"p50", Num(s.p50)},
                {"p95", Num(s.p95)}, {"p99", Num(s.p99)}, {"max", Num(s.max)}, {"low1_fps", Num(s.low1Fps)}};
    }

    bool Write(const std::filesystem::path& path, bool csv) const {
        if (path.empty()) return true;
        std::error_code ec;
        if (path.has_parent_path()) std::filesystem::create_directories(path.parent_path(), ec);
        std::ofstream out(path, std::ios::binary);
        if (ec || !out) return false;
        if (csv) {
            Fields flat = top;
            for (const auto& [group, fields] : groups)
                for (const auto& field : fields) flat.push_back({group + "." + field.name, field.value, field.quoted});
            for (size_t i = 0; i < flat.size(); ++i) out << (i ? "," : "") << flat[i].name;
            out << '\n';
            for (size_t i = 0; i < flat.size(); ++i) {
                const auto& [name, value, quoted] = flat[i];
                out << (i ? "," : "");
                if (!quoted) out << value;
                else {
                    out << '"';
                    for (char c : value) { if (c == '"') out << '"'; out << c; }
                    out << '"';
                }
            }
            out << '\n';
        } else {
            out << "{\n";
            const auto write = [&](const Field& field) {
                out << JsonString(field.name) << ": " << (field.quoted ? JsonString(field.value) : field.value);
            };
            for (const auto& field : top) {
                out << "  ";
                write(field);
                out << ",\n";
            }
            for (size_t i = 0; i < groups.size(); ++i) {
                const auto& [name, fields] = groups[i];
                out << "  " << JsonString(name) << ": {\n";
                for (size_t j = 0; j < fields.size(); ++j) {
                    out << "    ";
                    write(fields[j]);
                    out << (j + 1 == fields.size() ? "\n" : ",\n");
                }
                out << (i + 1 == groups.size() ? "  }\n" : "  },\n");
            }
            out << "}\n";
        }
        out.close();
        return static_cast<bool>(out);
    }
};

}  // namespace envfx
