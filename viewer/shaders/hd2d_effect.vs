#version 330

layout(location = 0) in vec3 vertexPosition;
uniform mat4 sceneViewProj;
uniform vec3 center;
uniform vec3 axisX;
uniform vec3 axisZ;
out vec2 uv;

void main()
{
    uv = 2.0 * vertexPosition.xz;
    gl_Position = sceneViewProj * vec4(center + uv.x * axisX + uv.y * axisZ, 1.0);
}
