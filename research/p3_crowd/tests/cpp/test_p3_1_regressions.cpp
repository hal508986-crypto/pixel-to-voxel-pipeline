#include "animation_system.hpp"

#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>

using namespace vx;

namespace {

void check(bool condition, const char* message) {
    if (!condition) {
        std::cerr << "[FAIL] " << message << '\n';
        std::exit(1);
    }
}

SkeletonResource make_skeleton() {
    SkeletonResource skeleton;
    skeleton.bones.resize(NUM_BONES);
    for (auto& bone : skeleton.bones) {
        bone.parent_joint = -1;
        bone.ibm = mat4_identity();
    }
    return skeleton;
}

AnimChannel make_translation(uint32_t joint, float end_x) {
    AnimChannel channel;
    channel.joint_idx = joint;
    channel.path_type = 0;
    channel.times = {0.0f, 1.0f};
    channel.values = {0.0f, 0.0f, 0.0f, end_x, 0.0f, 0.0f};
    return channel;
}

void test_jump_holds_its_terminal_pose() {
    SkeletonResource skeleton = make_skeleton();
    AnimationResource animations;
    AnimClip jump;
    jump.name = "Jump";
    jump.duration = 1.0f;
    jump.loop = false;
    jump.channels.push_back(make_translation(0, 10.0f));
    animations.clips.push_back(jump);

    BoneMatrices16 pose{};
    evaluate_fk_skin_matrices(skeleton, animations, 0, 1.5f, pose);
    check(std::fabs(pose[0].m[12] - 10.0f) < 1e-4f,
          "Jump must hold its terminal pose after clip duration");
}

void test_pose_cache_holds_non_looping_endpoint() {
    SkeletonResource skeleton = make_skeleton();
    AnimationResource animations;
    AnimClip jump;
    jump.name = "Jump";
    jump.duration = 1.0f;
    jump.loop = false;
    jump.channels.push_back(make_translation(0, 10.0f));
    animations.clips.push_back(jump);

    PoseCache cache;
    cache.build(skeleton, animations, 2.0f);
    check(std::fabs(cache.lookup(0, 10.0f)[0].m[12] - 10.0f) < 1e-4f,
          "PoseCache must clamp a non-looping clip to its terminal sample");
}

void test_pose_cache_rejects_invalid_clip_and_empty_cache() {
    SkeletonResource skeleton = make_skeleton();
    AnimationResource animations;
    AnimClip idle;
    idle.name = "Idle";
    idle.duration = 1.0f;
    idle.channels.push_back(make_translation(0, 1.0f));
    animations.clips.push_back(idle);

    PoseCache empty;
    bool empty_rejected = false;
    try {
        (void)empty.lookup(0, 0.0f);
    } catch (const std::out_of_range&) {
        empty_rejected = true;
    }
    check(empty_rejected, "PoseCache lookup on an empty cache must throw out_of_range");

    PoseCache cache;
    cache.build(skeleton, animations);
    bool clip_rejected = false;
    try {
        (void)cache.lookup(-1, 0.0f);
    } catch (const std::out_of_range&) {
        clip_rejected = true;
    }
    check(clip_rejected, "PoseCache lookup with an invalid clip id must throw out_of_range");
}

void test_rotation_sampling_matches_gltf_linear_slerp() {
    SkeletonResource skeleton = make_skeleton();
    AnimationResource animations;
    AnimClip clip;
    clip.name = "Walk";
    clip.duration = 1.0f;
    AnimChannel rotation;
    rotation.joint_idx = 0;
    rotation.path_type = 1;
    rotation.times = {0.0f, 1.0f};
    const float half_angle = 60.0f * 3.14159265358979323846f / 180.0f;
    rotation.values = {0.0f, 0.0f, 0.0f, 1.0f,
                       0.0f, 0.0f, std::sin(half_angle), std::cos(half_angle)};
    clip.channels.push_back(rotation);
    animations.clips.push_back(clip);

    BoneMatrices16 pose{};
    evaluate_fk_skin_matrices(skeleton, animations, 0, 0.25f, pose);
    const float expected_angle = 30.0f * 3.14159265358979323846f / 180.0f;
    check(std::fabs(pose[0].m[0] - std::cos(expected_angle)) < 1e-4f &&
          std::fabs(pose[0].m[1] - std::sin(expected_angle)) < 1e-4f,
          "Rotation samples must match glTF LINEAR quaternion SLERP at subframes");
}

void test_playback_state_transitions_and_looping() {
    AnimationResource animations;
    AnimClip idle;
    idle.name = "Idle";
    idle.duration = 1.0f;
    idle.loop = true;
    animations.clips.push_back(idle);
    AnimClip jump;
    jump.name = "Jump";
    jump.duration = 1.0f;
    jump.loop = false;
    animations.clips.push_back(jump);

    AnimationInstance instance;
    check(!instance.play(animations, 9), "Invalid clip ids must be rejected");
    check(instance.play(animations, 0), "Valid clip should start");
    instance.advance(animations, 2.25f);
    check(std::fabs(instance.time_sec - 0.25f) < 1e-5f && instance.state == AnimationPlaybackState::Playing,
          "Loop clips must wrap while remaining in Playing state");
    instance.pause();
    instance.advance(animations, 1.0f);
    check(std::fabs(instance.time_sec - 0.25f) < 1e-5f, "Paused clips must not advance");
    instance.resume();
    check(instance.play(animations, 1), "Clip switch should succeed");
    instance.advance(animations, 2.0f);
    check(std::fabs(instance.time_sec - 1.0f) < 1e-5f && instance.state == AnimationPlaybackState::Finished,
          "One-shot clips must hold the endpoint and enter Finished");
}

} // namespace

int main() {
    test_jump_holds_its_terminal_pose();
    test_pose_cache_holds_non_looping_endpoint();
    test_pose_cache_rejects_invalid_clip_and_empty_cache();
    test_rotation_sampling_matches_gltf_linear_slerp();
    test_playback_state_transitions_and_looping();
    std::cout << "P3.1 animation regressions passed\n";
    return 0;
}
