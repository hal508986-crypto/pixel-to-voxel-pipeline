#version 330

// 整数倍の最近傍拡大。texelFetch で 1 テクセルを scale×scale 画素へ厳密に複製する。
uniform sampler2D sourceTex;
uniform int scale;
out vec4 finalColor;

void main()
{
    ivec2 p = ivec2(gl_FragCoord.xy) / scale;
    finalColor = vec4(texelFetch(sourceTex, p, 0).rgb, 1.0);
}
