#version 330
#include "relight_lighting.glsl"

uniform sampler2D texture0;
uniform sampler2D normalTex;
uniform sampler2D depthTex;
uniform sampler2D outsideTex;
uniform vec4 cellRect;
uniform vec3 camRight;
uniform vec3 camUp;
uniform vec3 camForward;
uniform vec3 camPosition;
uniform float ppm;
uniform float depthNear;
uniform float depthFar;
uniform int ink;
uniform int celSmooth;
uniform int referenceInkPass;
out vec4 finalColor;

ivec2 texturePixel(ivec2 pixel)
{
    if (referenceInkPass != 0) pixel.y = int(cellRect.w) - 1 - pixel.y;
    return ivec2(cellRect.xy) + pixel;
}

vec4 colorAt(ivec2 pixel)
{
    if (any(lessThan(pixel, ivec2(0))) || any(greaterThanEqual(pixel, ivec2(cellRect.zw))))
        return vec4(0.0);
    return texelFetch(texture0, texturePixel(pixel), 0);
}

vec3 normalAt(ivec2 pixel)
{
    vec3 n = normalize(texelFetch(normalTex, texturePixel(pixel), 0).rgb * 2.0 - 1.0);
    return normalize(n.x * camRight + n.y * camUp - n.z * camForward);
}

int stabilizedBand(ivec2 pixel, vec3 base, int band)
{
    int votes[3] = int[3](0, 0, 0);
    for (int y = -1; y <= 1; ++y)
    {
        for (int x = -1; x <= 1; ++x)
        {
            ivec2 neighbor = pixel + ivec2(x, y);
            vec4 color = colorAt(neighbor);
            // 輪郭と、目や装飾など近傍と明度差のある素材を保護する。
            if (color.a < 0.5) return band;
            if (length(color.rgb - base) <= 0.18)
                ++votes[celBand(normalAt(neighbor))];
        }
    }
    for (int candidate = 0; candidate < 3; ++candidate)
        if (votes[candidate] >= 5) return candidate;
    return band;
}

void main()
{
    ivec2 pixel = ivec2(int(gl_FragCoord.x), int(cellRect.w - gl_FragCoord.y));
    vec4 base = colorAt(pixel);
    if (base.a < 0.5)
    {
        bool edge = colorAt(pixel + ivec2(-1, 0)).a > 0.5 ||
                    colorAt(pixel + ivec2( 1, 0)).a > 0.5 ||
                    colorAt(pixel + ivec2(0, -1)).a > 0.5 ||
                    colorAt(pixel + ivec2(0,  1)).a > 0.5;
        if (ink == 0 || !edge || texelFetch(outsideTex, pixel, 0).r < 0.5) discard;
        finalColor = vec4(vec3(18.0, 10.0, 22.0) / 255.0, 1.0);
        return;
    }
    if (referenceInkPass != 0)
    {
        finalColor = base;
        return;
    }
    vec3 normal = normalAt(pixel);
    vec2 bytes = floor(texelFetch(depthTex, texturePixel(pixel), 0).rg * 255.0 + 0.5);
    float depth = mix(depthNear, depthFar, (bytes.r * 256.0 + bytes.g) / 65535.0);
    vec2 offset = (vec2(pixel) + 0.5 - cellRect.zw * 0.5) / ppm;
    vec3 position = camPosition + camRight * offset.x - camUp * offset.y + camForward * depth;
    int band = celBand(normal);
    if (shadingModel == 2 && celSmooth != 0) band = stabilizedBand(pixel, base.rgb, band);
    finalColor = vec4(relight(base.rgb, position, normal, band, 1.0), 1.0);
}
