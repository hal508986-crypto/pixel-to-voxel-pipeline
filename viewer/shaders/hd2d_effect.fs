#version 330

in vec2 uv;
uniform vec4 tint;
uniform int ring;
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
