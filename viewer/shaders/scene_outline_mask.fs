#version 330

in vec2 fragTexCoord;
in vec4 fragColor;
uniform sampler2D texture0;
uniform vec4 colDiffuse;
uniform int outlineSelected;
out vec4 finalColor;

void main()
{
    if (texture(texture0, fragTexCoord).a * colDiffuse.a * fragColor.a < 0.05) discard;
    finalColor = vec4(0.0, 0.0, 0.0, float(outlineSelected));
}
