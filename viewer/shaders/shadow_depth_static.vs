#version 330

layout(location = 0) in vec3 vertexPosition;
layout(location = 10) in mat4 instanceTransform;
#ifdef ENVFX_FOLIAGE
layout(location = 5) in vec2 vertexTexCoord2;
#endif

uniform mat4 mvp;

void main()
{
    vec4 world = instanceTransform * vec4(vertexPosition, 1.0);
#ifdef ENVFX_FOLIAGE
    vec3 unusedNormal = vec3(0.0);
    foliageDeform(instanceTransform, vertexPosition, vertexTexCoord2, world.xyz, unusedNormal);
#endif
    gl_Position = mvp * world;
}
