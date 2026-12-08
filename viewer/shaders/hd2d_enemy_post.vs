#version 330
layout(location = 0) in vec3 vertexPosition;
void main()
{
    gl_Position = vec4(vertexPosition.xz * 2.0, 0.0, 1.0);
}
