#version 330
// 焼き込み済み GLB VFX（発光 color + RG8 depth）。敵の gl_FragDepth に対して深度テストされる。
uniform sampler2D texture0;
uniform sampler2D depthTex;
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
uniform float opacity;
uniform float brightness;
in vec2 cellPixel;
out vec4 finalColor;

void main()
{
    ivec2 pixel = clamp(ivec2(floor(cellPixel)), ivec2(0), ivec2(cellRect.zw) - 1);
    ivec2 p = ivec2(cellRect.xy) + pixel;
    vec4 base = texelFetch(texture0, p, 0);
    if (base.a < 0.5) discard;
    vec2 bytes = floor(texelFetch(depthTex, p, 0).rg * 255.0 + 0.5);
    float depth = mix(depthNear, depthFar, (bytes.r * 256.0 + bytes.g) / 65535.0);
    vec2 offset = (vec2(pixel) - pivot) / ppm;
    vec3 position = anchorWorld + offset.x * camRight - offset.y * camUp + (depth - depthOrigin) * camForward;
    vec4 clip = sceneViewProj * vec4(position, 1.0);
    gl_FragDepth = mix(gl_DepthRange.near, gl_DepthRange.far, clip.z / clip.w * 0.5 + 0.5);
    finalColor = vec4(min(base.rgb * brightness, vec3(1.0)), opacity);
}
