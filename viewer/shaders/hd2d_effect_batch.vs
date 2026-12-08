#version 330

// P4-S05: 接地影・VFX リングを種類ごとに 1 回の instanced draw で描く。
layout(location = 0) in vec2 corner;
layout(location = 1) in vec4 centerRing;
layout(location = 2) in vec4 radii;
layout(location = 3) in vec4 instanceTint;

uniform mat4 sceneViewProj;

out vec2 uv;
flat out vec4 tint;
flat out int ring;

void main()
{
    uv = corner * 2.0 - 1.0;
    tint = instanceTint;
    ring = int(centerRing.w + 0.5);
    vec3 position = centerRing.xyz + vec3(uv.x * radii.x, 0.0, uv.y * radii.y);
    gl_Position = sceneViewProj * vec4(position, 1.0);
}
