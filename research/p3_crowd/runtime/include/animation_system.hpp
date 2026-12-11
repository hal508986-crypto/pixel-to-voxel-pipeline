#pragma once

#include "vx_types.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <stdexcept>
#include <vector>

namespace vx {

using BoneMatrices16 = std::array<Mat4f, NUM_BONES>;

enum class AnimOptMode : uint8_t {
    EveryFrame = 0,
    DistanceThrottled = 1,
    ScreenSizeThrottled = 2,
    PoseCached = 3,
    HybridPoseAndLod = 4,
};

enum class AnimationPlaybackState : uint8_t { Stopped, Playing, Paused, Finished };

inline Mat4f mat4_identity() {
    Mat4f r{};
    r.m[0] = r.m[5] = r.m[10] = r.m[15] = 1.0f;
    return r;
}

inline Mat4f mat4_mul(const Mat4f& a, const Mat4f& b) {
    Mat4f r{};
    for (int col = 0; col < 4; ++col) {
        for (int row = 0; row < 4; ++row) {
            r.m[col * 4 + row] = a.m[row] * b.m[col * 4] + a.m[4 + row] * b.m[col * 4 + 1]
                + a.m[8 + row] * b.m[col * 4 + 2] + a.m[12 + row] * b.m[col * 4 + 3];
        }
    }
    return r;
}

inline Mat4f mat4_from_tr(const Vec3f& t, const Vec4f& q) {
    float x = q.x, y = q.y, z = q.z, w = q.w;
    const float n = std::sqrt(x * x + y * y + z * z + w * w);
    if (n > 1e-6f) { x /= n; y /= n; z /= n; w /= n; }
    Mat4f r{};
    r.m[0] = 1 - 2 * (y * y + z * z); r.m[4] = 2 * (x * y - z * w); r.m[8] = 2 * (x * z + y * w); r.m[12] = t.x;
    r.m[1] = 2 * (x * y + z * w); r.m[5] = 1 - 2 * (x * x + z * z); r.m[9] = 2 * (y * z - x * w); r.m[13] = t.y;
    r.m[2] = 2 * (x * z - y * w); r.m[6] = 2 * (y * z + x * w); r.m[10] = 1 - 2 * (x * x + y * y); r.m[14] = t.z;
    r.m[3] = r.m[7] = r.m[11] = 0.0f; r.m[15] = 1.0f;
    return r;
}

inline Vec4f quat_slerp(const Vec4f& a, const Vec4f& b, float t) {
    float dot = a.x * b.x + a.y * b.y + a.z * b.z + a.w * b.w;
    const float sign = dot < 0.0f ? -1.0f : 1.0f;
    dot = std::clamp(std::fabs(dot), 0.0f, 1.0f);
    if (dot > 0.9995f) {
        Vec4f r{a.x + (sign * b.x - a.x) * t, a.y + (sign * b.y - a.y) * t,
                a.z + (sign * b.z - a.z) * t, a.w + (sign * b.w - a.w) * t};
        const float n = std::sqrt(r.x * r.x + r.y * r.y + r.z * r.z + r.w * r.w);
        if (n > 1e-6f) { r.x /= n; r.y /= n; r.z /= n; r.w /= n; }
        return r;
    }
    const float theta = std::acos(dot);
    const float inv_sin = 1.0f / std::sin(theta);
    const float w0 = std::sin((1.0f - t) * theta) * inv_sin;
    const float w1 = std::sin(t * theta) * inv_sin * sign;
    return {a.x * w0 + b.x * w1, a.y * w0 + b.y * w1, a.z * w0 + b.z * w1, a.w * w0 + b.w * w1};
}

inline float normalize_clip_time(const AnimClip& clip, float time_sec) {
    const float t = std::isfinite(time_sec) ? std::max(0.0f, time_sec) : 0.0f;
    if (!(clip.duration > 1e-5f) || !std::isfinite(clip.duration)) return 0.0f;
    if (!clip.loop) return std::min(t, clip.duration);
    float wrapped = std::fmod(t, clip.duration);
    if (wrapped < 0.0f) wrapped += clip.duration;
    return wrapped;
}

inline void evaluate_fk_skin_matrices(
    const SkeletonResource& skel, const AnimationResource& anim, int clip_idx,
    float time_sec, BoneMatrices16& out_skin
) {
    if (skel.bones.size() < NUM_BONES) throw std::invalid_argument("skeleton must contain 16 bones");
    Vec3f lt[NUM_BONES];
    Vec4f lr[NUM_BONES];
    for (int i = 0; i < NUM_BONES; ++i) { lt[i] = skel.bones[i].base_t; lr[i] = skel.bones[i].base_r; }

    if (clip_idx >= 0 && clip_idx < static_cast<int>(anim.clips.size())) {
        const AnimClip& cl = anim.clips[static_cast<size_t>(clip_idx)];
        const float t = normalize_clip_time(cl, time_sec);
        for (const auto& ch : cl.channels) {
            const size_t components = ch.path_type == 0 ? 3u : 4u;
            if (ch.joint_idx >= NUM_BONES || ch.times.empty() || ch.values.size() < ch.times.size() * components) continue;
            size_t k = 0;
            while (k + 1 < ch.times.size() && ch.times[k + 1] <= t) ++k;
            const size_t k1 = std::min(k + 1, ch.times.size() - 1);
            const float dt = ch.times[k1] - ch.times[k];
            const float alpha = dt > 1e-6f ? std::clamp((t - ch.times[k]) / dt, 0.0f, 1.0f) : 0.0f;
            if (ch.path_type == 0) {
                const float* v0 = &ch.values[k * 3];
                const float* v1 = &ch.values[k1 * 3];
                lt[ch.joint_idx] = {v0[0] + (v1[0] - v0[0]) * alpha,
                                    v0[1] + (v1[1] - v0[1]) * alpha,
                                    v0[2] + (v1[2] - v0[2]) * alpha};
            } else {
                const float* v0 = &ch.values[k * 4];
                const float* v1 = &ch.values[k1 * 4];
                lr[ch.joint_idx] = quat_slerp({v0[0], v0[1], v0[2], v0[3]},
                                              {v1[0], v1[1], v1[2], v1[3]}, alpha);
            }
        }
    }

    Mat4f world[NUM_BONES];
    for (int i = 0; i < NUM_BONES; ++i) {
        const Mat4f local = mat4_from_tr(lt[i], lr[i]);
        const int p = skel.bones[i].parent_joint;
        world[i] = p >= 0 && p < i ? mat4_mul(world[p], local) : local;
        out_skin[i] = mat4_mul(world[i], skel.bones[i].ibm);
    }
}

class PoseCache {
public:
    void build(const SkeletonResource& skel, const AnimationResource& anim, float sample_fps = 30.0f) {
        if (!(sample_fps > 0.0f) || !std::isfinite(sample_fps)) throw std::invalid_argument("sample_fps must be finite and positive");
        fps_ = sample_fps;
        clips_.clear();
        clips_.resize(anim.clips.size());
        total_bytes_ = 0;
        for (size_t ci = 0; ci < anim.clips.size(); ++ci) {
            const AnimClip& clip = anim.clips[ci];
            const float duration = std::max(0.0f, clip.duration);
            const size_t frames = std::max<size_t>(1, static_cast<size_t>(std::ceil(duration * fps_)) + (clip.loop ? 0u : 1u));
            clips_[ci].loop = clip.loop;
            clips_[ci].duration = duration;
            clips_[ci].frames.resize(frames);
            for (size_t frame = 0; frame < frames; ++frame) {
                const float t = clip.loop ? static_cast<float>(frame) / fps_
                                          : std::min(duration, static_cast<float>(frame) / fps_);
                evaluate_fk_skin_matrices(skel, anim, static_cast<int>(ci), t, clips_[ci].frames[frame]);
            }
            total_bytes_ += frames * sizeof(BoneMatrices16);
        }
    }

    const BoneMatrices16& lookup(int clip_idx, float time_sec) const {
        if (clip_idx < 0 || static_cast<size_t>(clip_idx) >= clips_.size()) throw std::out_of_range("PoseCache clip id is out of range");
        const CachedClip& clip = clips_[static_cast<size_t>(clip_idx)];
        if (clip.frames.empty()) throw std::out_of_range("PoseCache clip has no samples");
        const float t = clip.loop ? normalize_clip_time(AnimClip{"", clip.duration, true, {}}, time_sec)
                                  : std::clamp(std::isfinite(time_sec) ? time_sec : 0.0f, 0.0f, clip.duration);
        size_t frame = static_cast<size_t>(std::floor(t * fps_));
        frame = std::min(frame, clip.frames.size() - 1);
        return clip.frames[frame];
    }

    bool try_lookup(int clip_idx, float time_sec, const BoneMatrices16*& out) const noexcept {
        if (clip_idx < 0 || static_cast<size_t>(clip_idx) >= clips_.size()) { out = nullptr; return false; }
        const auto& clip = clips_[static_cast<size_t>(clip_idx)];
        if (clip.frames.empty()) { out = nullptr; return false; }
        try { out = &lookup(clip_idx, time_sec); return true; }
        catch (...) { out = nullptr; return false; }
    }

    size_t memory_bytes() const { return total_bytes_; }

private:
    struct CachedClip { bool loop = true; float duration = 0.0f; std::vector<BoneMatrices16> frames; };
    float fps_ = 30.0f;
    std::vector<CachedClip> clips_;
    size_t total_bytes_ = 0;
};

struct AnimationInstance {
    int clip_idx = -1;
    float time_sec = 0.0f;
    float speed = 1.0f;
    float anim_accum = 0.0f;
    BoneMatrices16 skin_matrices{};
    bool dirty = true;
    AnimationPlaybackState state = AnimationPlaybackState::Stopped;

    bool play(const AnimationResource& animations, int next_clip, bool restart = true) {
        if (next_clip < 0 || static_cast<size_t>(next_clip) >= animations.clips.size()) return false;
        if (restart || clip_idx != next_clip) time_sec = 0.0f;
        clip_idx = next_clip;
        state = AnimationPlaybackState::Playing;
        dirty = true;
        return true;
    }
    void pause() { if (state == AnimationPlaybackState::Playing) state = AnimationPlaybackState::Paused; }
    void resume() { if (state == AnimationPlaybackState::Paused) state = AnimationPlaybackState::Playing; }
    void stop() { state = AnimationPlaybackState::Stopped; time_sec = 0.0f; dirty = true; }
    void advance(const AnimationResource& animations, float dt_sec) {
        if (state != AnimationPlaybackState::Playing || clip_idx < 0 || static_cast<size_t>(clip_idx) >= animations.clips.size()) return;
        const AnimClip& clip = animations.clips[static_cast<size_t>(clip_idx)];
        const float dt = std::isfinite(dt_sec) ? std::max(0.0f, dt_sec) : 0.0f;
        if (clip.loop) {
            time_sec = normalize_clip_time(clip, time_sec + dt * speed);
        } else {
            time_sec = std::clamp(time_sec + dt * speed, 0.0f, std::max(0.0f, clip.duration));
            if (time_sec >= clip.duration) state = AnimationPlaybackState::Finished;
        }
    }
};

} // namespace vx
