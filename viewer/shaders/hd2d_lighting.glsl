#include "relight_lighting.glsl"

uniform sampler2D sunDepth;
uniform mat4 lightViewProj;
uniform int receiveShadow;

float sunVisibility(vec3 position, vec3 normal)
{
    if (receiveShadow == 0) return 1.0;
    vec3 offset = normal * (0.008 + 0.008 * (1.0 - max(dot(normal, dirLight), 0.0)));
    vec4 clip = lightViewProj * vec4(position + offset, 1.0);
    vec3 projected = clip.xyz / clip.w * 0.5 + 0.5;
    if (any(lessThanEqual(projected, vec3(0.0))) || any(greaterThanEqual(projected, vec3(1.0))))
        return 1.0;
    ivec2 size = textureSize(sunDepth, 0);
    ivec2 center = ivec2(projected.xy * vec2(size));
    float visible = 0.0;
    for (int y = -1; y <= 1; ++y)
        for (int x = -1; x <= 1; ++x)
            visible += float(projected.z - 0.00006 <=
                texelFetch(sunDepth, clamp(center + ivec2(x,y), ivec2(0), size - 1), 0).r);
    return visible / 9.0;
}

vec3 mixedLighting(vec3 base, vec3 position, vec3 normal)
{
    const vec3 tones[3] = vec3[3](vec3(0.74, 0.72, 0.80), vec3(0.91, 0.90, 0.94),
                                 vec3(1.03, 1.02, 1.00));
    vec3 hemi = hemisphere(normal);
    vec3 direct = hemi + (tones[celBand(normal)] - hemi) * dirColor;
    direct += (hemi - hemisphere(vec3(0.0))) * 0.15;
    vec3 shade = mix(min(direct, vec3(0.62, 0.64, 0.75)), direct, sunVisibility(position, normal));
    // 輝度を抑え、RGB を同じ倍率で縮めて点光源の色相を保つ。
    vec3 light = pointLighting(position, normal, 1.0);
    light *= 0.22 / max(0.22, max(light.r, max(light.g, light.b)));
    vec3 lit = base * (shade + light);
    return lit / max(1.0, max(lit.r, max(lit.g, lit.b)));
}
