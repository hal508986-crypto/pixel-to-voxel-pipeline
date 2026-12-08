#version 330

in vec2 fragTexCoord;
in vec4 fragColor;
uniform sampler2D texture0;
uniform vec4 colDiffuse;

void main()
{
    // カメラ側と同じアルファ判定を通ったフラグメントだけを光源の深度へ書く。
    if (texture(texture0, fragTexCoord).a * colDiffuse.a * fragColor.a < 0.5) discard;
}
