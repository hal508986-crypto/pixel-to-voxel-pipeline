#version 330
#include "relight_lighting.glsl"

in vec2 fragTexCoord;
in vec4 fragColor;
in vec3 fragWorldPos;
in vec3 fragWorldNormal;
uniform sampler2D texture0;
uniform vec4 colDiffuse;
uniform int pointShadowEnabled;
uniform sampler2D pointShadowMap;
uniform mat4 pointShadowProjection;
uniform vec3 pointShadowForward;
out vec4 finalColor;

float pointVisibility()
{
    if (pointShadowEnabled == 0) return 1.0;
    vec4 clip = pointShadowProjection * vec4(fragWorldPos, 1.0);
    if (clip.w <= 0.0) return 1.0;
    vec2 uv = clip.xy / clip.w * 0.5 + 0.5;
    if (any(lessThan(uv, vec2(0.0))) || any(greaterThanEqual(uv, vec2(1.0)))) return 1.0;
    vec4 nearest = texelFetch(pointShadowMap, ivec2(uv * vec2(textureSize(pointShadowMap, 0))), 0);
    vec2 bytes = floor(nearest.rg * 255.0 + 0.5);
    float distance = (bytes.r * 256.0 + bytes.g) / 65535.0 * pointPositionRadius[0].w;
    float receiver = dot(fragWorldPos - pointPositionRadius[0].xyz, pointShadowForward);
    return nearest.a > 0.5 && receiver > distance + 0.008 ? 0.0 : 1.0;
}

void main()
{
    vec4 base = texture(texture0, fragTexCoord) * colDiffuse * fragColor;
    if (base.a < 0.05) discard;
    vec3 normal = normalize(fragWorldNormal);
    finalColor = vec4(relight(base.rgb, fragWorldPos, normal, celBand(normal), pointVisibility()), 1.0);
}
