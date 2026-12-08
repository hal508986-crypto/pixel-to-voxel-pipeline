#version 330

#define MAX_BONE_NUM 64

in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;
in vec4 vertexColor;
in vec4 vertexBoneIds;
in vec4 vertexBoneWeights;
layout(location = 10) in mat4 instanceTransform;

uniform mat4 mvp;
uniform int useSkinning;
uniform mat4 boneMatrices[MAX_BONE_NUM];

out vec2 fragTexCoord;
out vec4 fragColor;
out vec3 fragNormal;
out vec3 fragPosition;

void main()
{
    vec4 localPos = vec4(vertexPosition, 1.0);
    vec3 localNormal = vertexNormal;

    if (useSkinning != 0)
    {
        int b0 = clamp(int(vertexBoneIds.x + 0.5), 0, MAX_BONE_NUM - 1);
        int b1 = clamp(int(vertexBoneIds.y + 0.5), 0, MAX_BONE_NUM - 1);
        int b2 = clamp(int(vertexBoneIds.z + 0.5), 0, MAX_BONE_NUM - 1);
        int b3 = clamp(int(vertexBoneIds.w + 0.5), 0, MAX_BONE_NUM - 1);

        mat4 skinMat =
            boneMatrices[b0] * vertexBoneWeights.x +
            boneMatrices[b1] * vertexBoneWeights.y +
            boneMatrices[b2] * vertexBoneWeights.z +
            boneMatrices[b3] * vertexBoneWeights.w;

        float wSum = vertexBoneWeights.x + vertexBoneWeights.y + vertexBoneWeights.z + vertexBoneWeights.w;
        if (wSum > 0.0001)
        {
            localPos = skinMat * localPos;
            localNormal = mat3(skinMat) * localNormal;
        }
    }

    vec4 worldPos = instanceTransform * localPos;
    fragPosition = worldPos.xyz;
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
    fragNormal = normalize(mat3(instanceTransform) * localNormal);

    gl_Position = mvp * worldPos;
}
