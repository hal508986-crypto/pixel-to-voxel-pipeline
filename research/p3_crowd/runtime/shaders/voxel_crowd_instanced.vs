#version 330 core

layout(location = 0) in vec3 vertexPosition;
layout(location = 1) in vec3 vertexNormal;
layout(location = 2) in vec2 vertexTexCoord;
layout(location = 3) in uint vertexJointId;
layout(location = 4) in uint vertexPaletteIndex;
layout(location = 10) in mat4 instanceTransform;
layout(location = 14) in vec4 instanceMeta; // x=palette row, y=pose row

uniform mat4 matViewProj;
uniform samplerBuffer uBonePoseTBO;

out vec3 fragNormal;
flat out int fragPaletteIndex;
flat out int fragPaletteRow;

mat4 fetchBoneMatrix(int poseIdx, int boneId) {
    int base = (poseIdx * 16 + boneId) * 4;
    return mat4(texelFetch(uBonePoseTBO, base + 0), texelFetch(uBonePoseTBO, base + 1),
                texelFetch(uBonePoseTBO, base + 2), texelFetch(uBonePoseTBO, base + 3));
}

void main() {
    mat4 skinMat = fetchBoneMatrix(int(instanceMeta.y + 0.5), int(vertexJointId));
    vec4 worldPos = instanceTransform * skinMat * vec4(vertexPosition, 1.0);
    fragNormal = normalize(mat3(instanceTransform) * mat3(skinMat) * vertexNormal);
    fragPaletteIndex = int(vertexPaletteIndex);
    fragPaletteRow = int(instanceMeta.x + 0.5);
    gl_Position = matViewProj * worldPos;
}
