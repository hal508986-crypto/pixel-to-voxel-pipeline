#version 330
#include "hd2d_lighting.glsl"

uniform sampler2D texture0;
uniform sampler2D normalTex;
uniform sampler2D depthTex;
uniform sampler2D outsideTex;
uniform vec4 cellRect;
uniform vec2 pivot;
uniform float ppm;
uniform float depthNear;
uniform float depthFar;
uniform float depthOrigin;
uniform vec3 anchorWorld;
uniform vec3 camRight;
uniform vec3 camUp;
uniform vec3 camForward;
uniform mat4 sceneViewProj;
uniform int trueDepth;
uniform int diagnostic;
uniform vec3 objectColor;
in vec2 cellPixel;
out vec4 finalColor;

bool inside(ivec2 p)
{
    return all(greaterThanEqual(p, ivec2(0))) && all(lessThan(p, ivec2(cellRect.zw)));
}

ivec2 atlasPixel(ivec2 p) { return ivec2(cellRect.xy) + p; }

float bakedDepth(ivec2 p)
{
    vec2 bytes = floor(texelFetch(depthTex, atlasPixel(p), 0).rg * 255.0 + 0.5);
    return mix(depthNear, depthFar, (bytes.r * 256.0 + bytes.g) / 65535.0);
}

void main()
{
    ivec2 pixel = clamp(ivec2(floor(cellPixel)), ivec2(0), ivec2(cellRect.zw) - 1);
    vec4 base = texelFetch(texture0, atlasPixel(pixel), 0);
    bool ink = base.a < 0.5;
    ivec2 surfacePixel = pixel;
    float depth;
    if (ink)
    {
        if (texelFetch(outsideTex, pixel, 0).r < 0.5) discard;
        const ivec2 cross[4] = ivec2[4](ivec2(-1,0), ivec2(1,0), ivec2(0,-1), ivec2(0,1));
        depth = depthFar + 1.0;
        for (int i = 0; i < 4; ++i)
        {
            ivec2 neighbor = pixel + cross[i];
            if (!inside(neighbor)) continue;
            if (texelFetch(texture0, atlasPixel(neighbor), 0).a < 0.5) continue;
            float candidate = bakedDepth(neighbor);
            if (candidate < depth) { depth = candidate; surfacePixel = neighbor; }
        }
        if (depth > depthFar) discard;
    }
    else depth = bakedDepth(pixel);

    vec2 offset = (vec2(surfacePixel) - pivot) / ppm;
    vec3 position = anchorWorld + offset.x * camRight - offset.y * camUp +
                    (depth - depthOrigin) * camForward;
    vec4 clip = sceneViewProj * vec4(position, 1.0);
    gl_FragDepth = trueDepth != 0
        ? mix(gl_DepthRange.near, gl_DepthRange.far, clip.z / clip.w * 0.5 + 0.5)
        : gl_FragCoord.z;
    if (diagnostic != 0) finalColor = vec4(objectColor, ink ? 0.5 : 1.0);
    else if (ink) finalColor = vec4(vec3(18.0, 10.0, 22.0) / 255.0, 1.0);
    else
    {
        vec3 n = texelFetch(normalTex, atlasPixel(pixel), 0).rgb * 2.0 - 1.0;
        vec3 normal = normalize(n.x * camRight + n.y * camUp - n.z * camForward);
        finalColor = vec4(mixedLighting(base.rgb, position, normal), 1.0);
    }
}
