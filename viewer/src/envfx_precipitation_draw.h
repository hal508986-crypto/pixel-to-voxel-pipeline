#pragma once
#include "envfx_precipitation.h"
#include "envfx_fog.h"
#include "voxel_postfx.h"
#include "rlgl.h"

namespace envfx {
// sceneRt 自体には描かず、提示先で sceneRt の深度を参照する。
struct PrecipitationDraw {
    Shader shader{};
    int depthLoc = -1, sizeLoc = -1, fogEnabledLoc = -1, fogDensityLoc = -1;
    int fogVisibilityLoc = -1, fogHeightMinLoc = -1, fogHeightMaxLoc = -1, fogBaseHeightLoc = -1;
    int fogInverseViewProjectionLoc = -1, fogIsPerspectiveLoc = -1, fogNearLoc = -1, fogFarLoc = -1;
    int fogColorLoc = -1;
    bool Load() {
        static const char* fragment = R"(#version 330
in vec4 fragColor;
uniform sampler2D sceneDepth;
uniform vec2 viewportSize;
uniform int fogEnabled;
uniform int fogIsPerspective;
uniform float fogDensity;
uniform float fogVisibility;
uniform float fogHeightMin;
uniform float fogHeightMax;
uniform float fogBaseHeight;
uniform float fogNear;
uniform float fogFar;
uniform vec3 fogColor;
uniform mat4 fogInverseViewProjection;
out vec4 finalColor;
vec3 worldAt(vec2 uv, float depth, out bool valid) {
    vec4 world = fogInverseViewProjection * vec4(uv * 2.0 - 1.0, depth * 2.0 - 1.0, 1.0);
    valid = abs(world.w) >= 0.000001;
    return valid ? world.xyz / world.w : vec3(0.0);
}
float linearFogDepth(float depth) {
    if (fogIsPerspective != 0) {
        float ndc = depth * 2.0 - 1.0;
        return (2.0 * fogNear * fogFar) / max(0.0001, fogFar + fogNear - ndc * (fogFar - fogNear));
    }
    return fogNear + depth * (fogFar - fogNear);
}
float fogLayerDistance(vec3 origin, vec3 endpoint, float maxDistance) {
    if (maxDistance <= 0.0 || fogHeightMax <= fogHeightMin) return 0.0;
    float lo = fogBaseHeight + fogHeightMin;
    float hi = fogBaseHeight + fogHeightMax;
    float deltaY = endpoint.y - origin.y;
    if (abs(deltaY) < maxDistance * 0.00001) return origin.y >= lo && origin.y <= hi ? maxDistance : 0.0;
    float a = (lo - origin.y) / deltaY;
    float b = (hi - origin.y) / deltaY;
    float begin = max(0.0, min(a, b));
    float end = min(1.0, max(a, b));
    return max(0.0, end - begin) * maxDistance;
}
void main() {
    vec2 uv = gl_FragCoord.xy / viewportSize;
    float depth = texture(sceneDepth, uv).r;
    if (gl_FragCoord.z > depth + 0.00001) discard;
    vec4 color = fragColor;
    if (fogEnabled != 0 && fogDensity > 0.0 && fogVisibility > 0.0) {
        bool validNear, validParticle;
        vec3 nearWorld = worldAt(uv, 0.0, validNear);
        vec3 particleWorld = worldAt(uv, gl_FragCoord.z, validParticle);
        vec3 segment = particleWorld - nearWorld;
        float segmentLength = length(segment);
        if (validNear && validParticle && segmentLength > 0.0001) {
            float layerLength = fogLayerDistance(nearWorld, particleWorld, segmentLength);
            float opticalDepth = clamp(fogDensity, 0.0, 1.0) *
                (max(0.0, linearFogDepth(gl_FragCoord.z)) / fogVisibility + layerLength * 1.8 / fogVisibility);
            float fogAmount = 1.0 - exp(-min(opticalDepth, 20.0));
            color.rgb = mix(color.rgb, fogColor, fogAmount);
        }
    }
    finalColor = color;
})";
        shader = LoadShaderFromMemory(nullptr, fragment);
        depthLoc = GetShaderLocation(shader, "sceneDepth");
        sizeLoc = GetShaderLocation(shader, "viewportSize");
        fogEnabledLoc = GetShaderLocation(shader, "fogEnabled");
        fogDensityLoc = GetShaderLocation(shader, "fogDensity");
        fogVisibilityLoc = GetShaderLocation(shader, "fogVisibility");
        fogHeightMinLoc = GetShaderLocation(shader, "fogHeightMin");
        fogHeightMaxLoc = GetShaderLocation(shader, "fogHeightMax");
        fogBaseHeightLoc = GetShaderLocation(shader, "fogBaseHeight");
        fogInverseViewProjectionLoc = GetShaderLocation(shader, "fogInverseViewProjection");
        fogIsPerspectiveLoc = GetShaderLocation(shader, "fogIsPerspective");
        fogNearLoc = GetShaderLocation(shader, "fogNear");
        fogFarLoc = GetShaderLocation(shader, "fogFar");
        fogColorLoc = GetShaderLocation(shader, "fogColor");
        return shader.id != 0 && depthLoc >= 0 && sizeLoc >= 0 && fogEnabledLoc >= 0 &&
            fogDensityLoc >= 0 && fogVisibilityLoc >= 0 && fogHeightMinLoc >= 0 &&
            fogHeightMaxLoc >= 0 && fogBaseHeightLoc >= 0 && fogInverseViewProjectionLoc >= 0 &&
            fogIsPerspectiveLoc >= 0 && fogNearLoc >= 0 && fogFarLoc >= 0 && fogColorLoc >= 0;
    }
    void Unload() { if (shader.id) UnloadShader(shader); shader = {}; }
    void Draw(const DepthRenderTarget& scene, const Camera3D& camera,
              const std::vector<PrecipitationParticle>& particles, float zNear, float zFar,
              bool fogEnabled, float fogDensity, const FogSettings& fog) const {
        if (!shader.id || !scene.loaded || particles.empty()) return;
        const float size[] = {float(scene.rt.texture.width), float(scene.rt.texture.height)};
        const Vector3 forward = Vector3Normalize(Vector3Subtract(camera.target, camera.position));
        const Vector3 right = Vector3Scale(Vector3Normalize(Vector3CrossProduct(forward, camera.up)), 0.012f);
        const Vector3 cameraRight = Vector3Normalize(Vector3CrossProduct(forward, camera.up));
        const Vector3 cameraUp = Vector3Normalize(camera.up);
        rlSetClipPlanes(zNear, zFar);
        BeginMode3D(camera);
        BeginShaderMode(shader);
        SetShaderValue(shader, sizeLoc, size, SHADER_UNIFORM_VEC2);
        SetShaderValueTexture(shader, depthLoc, scene.rt.depth);
        const int applyFog = fogEnabled && fogDensity > 0.0f ? 1 : 0;
        SetShaderValue(shader, fogEnabledLoc, &applyFog, SHADER_UNIFORM_INT);
        if (applyFog) {
            const float visibility = float(fog.referenceVisibilityM), heightMin = float(fog.heightMinM);
            const float heightMax = float(fog.heightMaxM), baseHeight = float(fog.baseHeightM);
            const float color[3] = {float(fog.color[0]), float(fog.color[1]), float(fog.color[2])};
            const int perspective = camera.projection == CAMERA_PERSPECTIVE ? 1 : 0;
            const float viewportAspect = size[0] / size[1];
            const Matrix view = MatrixLookAt(camera.position, camera.target, camera.up);
            const Matrix projection = perspective
                ? MatrixPerspective(camera.fovy * DEG2RAD, viewportAspect, zNear, zFar)
                : MatrixOrtho(-camera.fovy * viewportAspect * 0.5, camera.fovy * viewportAspect * 0.5,
                              -camera.fovy * 0.5, camera.fovy * 0.5, zNear, zFar);
            const Matrix inverseViewProjection = MatrixInvert(MatrixMultiply(view, projection));
            SetShaderValue(shader, fogDensityLoc, &fogDensity, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shader, fogVisibilityLoc, &visibility, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shader, fogHeightMinLoc, &heightMin, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shader, fogHeightMaxLoc, &heightMax, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shader, fogBaseHeightLoc, &baseHeight, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shader, fogIsPerspectiveLoc, &perspective, SHADER_UNIFORM_INT);
            SetShaderValue(shader, fogNearLoc, &zNear, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shader, fogFarLoc, &zFar, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shader, fogColorLoc, color, SHADER_UNIFORM_VEC3);
            SetShaderValueMatrix(shader, fogInverseViewProjectionLoc, inverseViewProjection);
        }
        rlDisableDepthTest();
        rlDisableDepthMask();
        rlBegin(RL_QUADS);
        for (const auto& p : particles) {
            const Vector3 v{p.x, p.y, p.z};
            const float depth = Vector3DotProduct(Vector3Subtract(v, camera.target), forward);
            const float depthFade = std::clamp(0.85f - depth * 0.012f, 0.6f, 1.0f);
            rlColor4ub(p.flake ? 232 : 195, p.flake ? 240 : 215, p.flake ? 248 : 230,
                static_cast<unsigned char>((p.flake ? 175 : 145) * p.alpha * depthFade));
            if (p.flake) {
                const float half = p.size * 0.5f;
                const auto quad = [&](Vector3 axis, Vector3 acrossAxis, float along, float across) {
                    const Vector3 a = Vector3Add(Vector3Scale(axis, -along), Vector3Scale(acrossAxis, -across));
                    const Vector3 b = Vector3Add(Vector3Scale(axis, along), Vector3Scale(acrossAxis, -across));
                    const Vector3 c = Vector3Add(Vector3Scale(axis, along), Vector3Scale(acrossAxis, across));
                    const Vector3 d = Vector3Add(Vector3Scale(axis, -along), Vector3Scale(acrossAxis, across));
                    rlVertex3f(v.x + a.x, v.y + a.y, v.z + a.z); rlVertex3f(v.x + b.x, v.y + b.y, v.z + b.z);
                    rlVertex3f(v.x + c.x, v.y + c.y, v.z + c.z); rlVertex3f(v.x + d.x, v.y + d.y, v.z + d.z);
                };
                const Vector3 diagonalA = Vector3Normalize(Vector3Add(cameraRight, cameraUp));
                const Vector3 diagonalB = Vector3Normalize(Vector3Subtract(cameraRight, cameraUp));
                quad(cameraUp, cameraRight, half, half * 0.24f);
                quad(cameraRight, cameraUp, half, half * 0.24f);
                quad(diagonalA, diagonalB, half * 0.78f, half * 0.18f);
                quad(diagonalB, diagonalA, half * 0.78f, half * 0.18f);
                continue;
            }
            const int count = p.splash ? 2 : 1;
            for (int i = 0; i < count; ++i) {
                const float direction = i == 0 ? -1.0f : 1.0f;
                const Vector3 top{v.x + direction * p.tiltX, v.y + p.length, v.z + direction * p.tiltZ};
                const auto a = Vector3Subtract(v, right);
                const auto b = Vector3Add(v, right);
                const auto c = Vector3Add(top, right);
                const auto d = Vector3Subtract(top, right);
                rlVertex3f(a.x, a.y, a.z); rlVertex3f(b.x, b.y, b.z);
                rlVertex3f(c.x, c.y, c.z); rlVertex3f(d.x, d.y, d.z);
            }
        }
        rlEnd();
        rlDrawRenderBatchActive();
        rlEnableDepthMask();
        rlEnableDepthTest();
        EndShaderMode();
        EndMode3D();
        rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);
    }
};
} // namespace envfx
