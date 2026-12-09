#pragma once

#include "hd2d_frame_stats.h"
#include "raylib.h"
#include "sysinfo.h"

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

namespace envfx {

struct Options {
    bool enabled = false, noHud = false, bench = false, vsync = false;
    double fixedTime = -1.0;
    float windSpeed = 4.0f, windYaw = 25.0f;
    bool windAB = false;
    bool modeSpecified = false;
    float captureOrthoEnd = 0.0f;
    std::string quality = "medium", mode = "persistent";
    int warmup = 120, frames = 600;
    std::filesystem::path jsonPath, csvPath;
    std::filesystem::path chestScript, captureDir = "outputs/envfx/capture";
    std::string chestPath = "static_cache";
    int captureFrames = 0;
    double captureFps = 60, captureStart = 0;
    uint32_t sceneSeed = 1337;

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
        else if (flag == "--envfx-bench") bench = true;
        else if (flag == "--bench-wind-ab") windAB = true;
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
        } else if (flag == "--bench-warmup") warmup = number();
        else if (flag == "--bench-frames") {
            frames = number();
            if (frames == 0) throw invalid();
        } else if (flag == "--bench-json") jsonPath = value();
        else if (flag == "--bench-csv") csvPath = value();
        else return false;
        return true;
    }
};

inline int SetBenchVsync(bool enabled) {
    const auto set = reinterpret_cast<int (__stdcall*)(int)>(FindViewerGlProc("wglSwapIntervalEXT"));
    const auto get = reinterpret_cast<int (__stdcall*)()>(FindViewerGlProc("wglGetSwapIntervalEXT"));
    const bool applied = set && set(enabled ? 1 : 0);
    const int actual = get ? get() : -1;
    if ((!applied && actual == -1) || (actual >= 0 && actual != static_cast<int>(enabled)))
        std::cerr << "[ENVFX WARNING] Requested VSync interval could not be confirmed\n";
    return actual >= 0 ? actual : (applied ? static_cast<int>(enabled) : -1);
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

    std::vector<double> samples;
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
    int Total() const { return shadow + opaque + envfx + rigged + postprocess + chestStatic + chestDynamic + particles; }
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
