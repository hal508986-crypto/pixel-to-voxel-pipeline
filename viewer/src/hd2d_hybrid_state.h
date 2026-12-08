#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace hybrid {

enum class RenderRep { Sprite2D, Model3D };
enum class Transition { None, FlashMask, ShadowFade };
enum class TransitionMode { HardCut, FlashMask };
using Position = std::array<float, 3>;

struct ClipEvent {
    std::string name;
    double time_sec;
};

struct Clip {
    std::string name;
    double duration_sec;
    bool loop;
    std::vector<ClipEvent> events;
};

struct FiredEvent {
    std::string event_name;
    std::uint64_t cycle_index;
    double continuous_time_sec;
    RenderRep fired_while_mode;
};

struct CharacterState {
    std::string character_id, asset_id, source_glb_sha256;
    std::string equipment_variant = "default", palette_id = "default";
    std::string clip_name;
    double clip_time_sec = 0, clip_duration_sec = 0;
    bool clip_loop = false;
    std::uint64_t clip_cycle_index = 0;
    double continuous_time_sec = 0, cycle_start_sec = 0;
    Position world_pos{}, root_motion_offset{};
    float facing_yaw_deg = 0;
    int sprite_direction = -1;
    int hp = 100, max_hp = 100, mp = 30;
    RenderRep active_renderer = RenderRep::Sprite2D;
    RenderRep requested_renderer = RenderRep::Sprite2D;
    Transition transition_state = Transition::None;
    double transition_progress = 1;
    float shadow_proxy_alpha = 0;
    std::vector<FiredEvent> event_history;
};

struct LodPolicy {
    float enter_3d_fovy = 7, exit_3d_fovy = 9;
    float direction_hysteresis_deg = 5;

    void validate() const {
        if (!(enter_3d_fovy > 0 && enter_3d_fovy < exit_3d_fovy &&
              std::isfinite(exit_3d_fovy) && direction_hysteresis_deg >= 0 &&
              direction_hysteresis_deg < 22.5f))
            throw std::invalid_argument("Invalid LOD/direction hysteresis thresholds");
    }
};

inline int snapDirection(float yaw) {
    const auto step = std::lround(std::remainder(yaw, 360.0f) / 45.0f);
    return static_cast<int>((step + 8) % 8);
}

struct LodState {
    bool closeRange = false;
    int lod_switches = 0, direction_switches = 0;

    void update(CharacterState &state, const LodPolicy &policy, float fovy, float cameraYaw) {
        const bool previous = closeRange;
        if (fovy <= policy.enter_3d_fovy) closeRange = true;
        if (fovy >= policy.exit_3d_fovy) closeRange = false;
        lod_switches += previous != closeRange;

        const float yaw = cameraYaw - state.facing_yaw_deg;
        const int old = state.sprite_direction;
        if (old < 0 || std::abs(std::remainder(yaw - 45.0f * static_cast<float>(old), 360.0f)) >
                           22.5f + policy.direction_hysteresis_deg)
            state.sprite_direction = snapDirection(yaw);
        direction_switches += old >= 0 && old != state.sprite_direction;
    }
};

class EventDispatcher {
public:
    void play(CharacterState &state, const Clip &clip) const {
        if (!std::isfinite(clip.duration_sec) || clip.duration_sec <= 0)
            throw std::invalid_argument("Invalid clip duration");
        if (!state.clip_name.empty()) ++state.clip_cycle_index;
        state.clip_name = clip.name;
        state.clip_time_sec = 0;
        state.clip_duration_sec = clip.duration_sec;
        state.clip_loop = clip.loop;
        state.cycle_start_sec = state.continuous_time_sec;
        emitThrough(state, clip, 0);
    }

    void advance(CharacterState &state, const Clip &clip, double dt) const {
        if (!std::isfinite(dt) || dt < 0 || state.clip_name != clip.name ||
            state.clip_duration_sec != clip.duration_sec || state.clip_loop != clip.loop)
            throw std::invalid_argument("Invalid animation advance");
        const double end = state.continuous_time_sec + dt;
        double elapsed = end - state.cycle_start_sec;
        const double duration = state.clip_duration_sec;
        while (state.clip_loop && reaches(elapsed, duration)) {
            emitThrough(state, clip, duration);
            ++state.clip_cycle_index;
            state.cycle_start_sec += duration;
            elapsed = end - state.cycle_start_sec;
        }
        state.clip_time_sec = std::clamp(elapsed, 0.0, duration);
        state.continuous_time_sec = end;
        emitThrough(state, clip, state.clip_time_sec);
    }

private:
    static bool reaches(double tick, double marker) { return tick >= marker - 1e-12; }

    static void emitThrough(CharacterState &state, const Clip &clip, double time) {
        // ローダーはイベントを時刻順に並べる。同名イベントはサイクル内の初回だけ発火する。
        for (const auto &event : clip.events) {
            if (!reaches(time, event.time_sec)) break;
            bool fired = false;
            for (auto it = state.event_history.rbegin(); it != state.event_history.rend() &&
                 it->cycle_index == state.clip_cycle_index; ++it) {
                if (it->event_name == event.name) { fired = true; break; }
            }
            if (!fired) state.event_history.push_back({event.name, state.clip_cycle_index,
                state.cycle_start_sec + event.time_sec, state.active_renderer});
        }
    }
};

struct CameraState {
    float yaw = 45, elevation = 30, zoom = 1;

    bool baked() const {
        return std::remainder(yaw, 45.0f) == 0 && elevation == 30 && zoom == 1;
    }
};

constexpr const char *representationName(RenderRep mode) {
    return mode == RenderRep::Sprite2D ? "sprite2d" : "model3d";
}

class SwitchController {
public:
    const CameraState &view() const { return camera; }

    bool request(CharacterState &state, RenderRep mode, TransitionMode transition) {
        if (mode == RenderRep::Sprite2D && !camera.baked()) return false;
        state.requested_renderer = mode;
        if (state.active_renderer == mode) return true;
        state.active_renderer = mode;
        state.transition_state = transition == TransitionMode::FlashMask
            ? Transition::FlashMask : Transition::ShadowFade;
        state.transition_progress = 0;
        return true;
    }

    template<class Observe>
    void setCamera(CharacterState &state, CameraState next, Observe observe) {
        if (!next.baked() && state.active_renderer != RenderRep::Model3D) {
            request(state, RenderRep::Model3D, TransitionMode::HardCut);
            observe(representationName(state.active_renderer));
        }
        camera = next;
        observe(camera.baked() ? "locked" : "orbit");
    }

    void setCamera(CharacterState &state, CameraState next) {
        setCamera(state, next, [](const char *) {});
    }

private:
    CameraState camera;
};

inline float smooth(float t) {
    t = std::clamp(t, 0.0f, 1.0f);
    return t * t * (3 - 2 * t);
}

}  // namespace hybrid
