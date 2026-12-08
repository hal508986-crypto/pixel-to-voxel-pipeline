#version 330

layout(location = 0) in vec3 vertexPosition;
uniform mat4 sceneViewProj;
uniform vec3 anchorWorld;
uniform vec3 camRight;
uniform vec3 camUp;
uniform vec4 cellRect;
uniform vec2 pivot;
uniform float ppm;
out vec2 cellPixel;

void main()
{
    cellPixel = (vertexPosition.xz + 0.5) * cellRect.zw;
    vec2 offset = (cellPixel - 0.5 - pivot) / ppm;
    gl_Position = sceneViewProj * vec4(anchorWorld + offset.x * camRight - offset.y * camUp, 1.0);
}
