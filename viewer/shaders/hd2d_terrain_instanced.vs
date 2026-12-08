#version 330

// P4-S05: 繰り返し地形タイルを 1 メッシュ 1 回の instanced draw で描く。
layout(location = 0) in vec3 vertexPosition;
layout(location = 1) in vec2 vertexTexCoord;
layout(location = 2) in vec3 vertexNormal;
layout(location = 3) in vec4 vertexColor;
layout(location = 10) in mat4 instanceModel;

uniform mat4 sceneViewProj;

out vec2 fragTexCoord;
out vec4 fragColor;
out vec3 fragWorldPos;
out vec3 fragWorldNormal;

vec3 safeUnit(vec3 value)
{
    float scale = max(abs(value.x), max(abs(value.y), abs(value.z)));
    if (!(scale > 0.0) || isinf(scale) || any(isnan(value))) return vec3(0.0, 1.0, 0.0);
    return normalize(value / scale);
}

void main()
{
    vec4 world = instanceModel * vec4(vertexPosition, 1.0);
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
    // 非一様スケールでも正しい法線行列を使う（タイルは頂点数が少ないので頂点ごとの逆行列で足りる）。
    fragWorldNormal = safeUnit(transpose(inverse(mat3(instanceModel))) * vertexNormal);
    fragWorldPos = world.xyz;
    gl_Position = sceneViewProj * world;
}
