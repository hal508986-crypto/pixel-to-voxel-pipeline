#version 330

layout(location = 0) in vec3 vertexPosition;
layout(location = 1) in vec2 vertexTexCoord;
layout(location = 2) in vec3 vertexNormal;
layout(location = 3) in vec4 vertexColor;
layout(location = 6) in vec4 vertexBoneIds;
layout(location = 7) in vec4 vertexBoneWeights;

uniform mat4 mvp;
uniform mat4 matModel;
uniform mat4 matNormal;
uniform int useSkinning;
uniform mat4 boneMatrices[64];

invariant out vec2 fragTexCoord;
invariant out vec4 fragColor;
out vec3 fragNormal;
out vec3 fragWorldPos;
out vec3 fragWorldNormal;
invariant gl_Position;

vec3 safeUnit(vec3 value)
{
    float scale = max(abs(value.x), max(abs(value.y), abs(value.z)));
    if (!(scale > 0.0) || isinf(scale) || any(isnan(value))) return vec3(0.0, 1.0, 0.0);
    return normalize(value / scale);
}

void main()
{
    vec4 pos = vec4(vertexPosition, 1.0);
    vec3 normal = vertexNormal;
    if (useSkinning != 0 && dot(vertexBoneWeights, vec4(1.0)) > 0.0001)
    {
        ivec4 ids = ivec4(vertexBoneIds + 0.5);
        mat4 skin =
            boneMatrices[ids.x] * vertexBoneWeights.x +
            boneMatrices[ids.y] * vertexBoneWeights.y +
            boneMatrices[ids.z] * vertexBoneWeights.z +
            boneMatrices[ids.w] * vertexBoneWeights.w;
        pos = skin * pos;
        mat3 linearSkin = mat3(skin);
        float det = determinant(linearSkin);
        if (det != 0.0 && !isnan(det) && !isinf(det))
            normal = transpose(inverse(linearSkin)) * normal;
    }
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
    fragNormal = mat3(matNormal) * normal;
    if (any(isnan(fragNormal)) || any(isinf(fragNormal))) fragNormal = vec3(0.0, 1.0, 0.0);
    fragWorldNormal = safeUnit(fragNormal);
    fragWorldPos = (matModel * pos).xyz;
    gl_Position = mvp * pos;
}
