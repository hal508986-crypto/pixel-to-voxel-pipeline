#version 330

layout(location = 0) in vec3 vertexPosition;
layout(location = 10) in mat4 instanceTransform;
#ifdef ENVFX_FOLIAGE
layout(location = 5) in vec2 vertexTexCoord2;
#if ENVFX_WIND_IMPL == 4
layout(location = 14) in vec4 instanceWind;   // E5b-1: インスタンスごとの風（CPU 計算、divisor 1）
#endif
#endif

uniform mat4 mvp;

void main()
{
    vec4 world = instanceTransform * vec4(vertexPosition, 1.0);
#ifdef ENVFX_FOLIAGE
    vec3 unusedNormal = vec3(0.0);
#if ENVFX_WIND_IMPL == 4
    foliageDeform(instanceTransform, vertexPosition, vertexTexCoord2, instanceWind, world.xyz, unusedNormal);
#else
    foliageDeform(instanceTransform, vertexPosition, vertexTexCoord2, vec4(0.0), world.xyz, unusedNormal);
#endif
#endif
    gl_Position = mvp * world;
}
