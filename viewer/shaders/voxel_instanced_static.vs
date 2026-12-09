#version 330

layout(location = 0) in vec3 vertexPosition;
layout(location = 1) in vec2 vertexTexCoord;
layout(location = 2) in vec3 vertexNormal;
layout(location = 3) in vec4 vertexColor;
layout(location = 10) in mat4 instanceTransform;
#ifdef ENVFX_FOLIAGE
layout(location = 5) in vec2 vertexTexCoord2;
#endif

uniform mat4 mvp;

out vec2 fragTexCoord;
out vec4 fragColor;
out vec3 fragNormal;
out vec3 fragPosition;
#if defined(ENVFX_WATER) && !defined(ENVFX_WATER_FAR)
out vec3 waterLocal;
flat out vec2 waterAxisX;
#endif

void main()
{
    vec4 worldPos = instanceTransform * vec4(vertexPosition, 1.0);
    fragNormal = normalize(mat3(instanceTransform) * vertexNormal);
#ifdef ENVFX_FOLIAGE
    foliageDeform(instanceTransform, vertexPosition, vertexTexCoord2, worldPos.xyz, fragNormal);
#endif
    fragPosition = worldPos.xyz;
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
#if defined(ENVFX_WATER) && !defined(ENVFX_WATER_FAR)
    // 頂点は既に逆変換後の座標。水平方向だけをワールドへ戻す。
    waterLocal = vertexPosition;
    waterAxisX = normalize(instanceTransform[0].xz);
#endif

    gl_Position = mvp * worldPos;
}
