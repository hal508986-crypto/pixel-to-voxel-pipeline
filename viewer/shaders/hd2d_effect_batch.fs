#version 330

// hd2d_effect.fs と同じ不透明度の式。tint と ring はインスタンスごとの値。
in vec2 uv;
flat in vec4 tint;
flat in int ring;
out vec4 finalColor;

void main()
{
    float r = length(uv);
    float opacity;
    if (ring != 0)
    {
        float distance = abs(r - 0.84);
        float glow = 1.0 - smoothstep(0.015, 0.14, distance);
        float core = 1.0 - smoothstep(0.012, 0.044, distance);
        opacity = 0.25 * glow + 0.75 * core;
    }
    else opacity = 1.0 - smoothstep(0.34, 1.0, r);
    if (opacity <= 0.0) discard;
    finalColor = vec4(tint.rgb, tint.a * opacity);
}
