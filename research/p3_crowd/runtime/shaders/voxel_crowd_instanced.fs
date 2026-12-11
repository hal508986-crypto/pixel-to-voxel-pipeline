#version 330 core

in vec3 fragNormal;
flat in int fragPaletteIndex;
flat in int fragPaletteRow;

uniform sampler2D uPaletteAtlas;
uniform vec3 uLightDir;
out vec4 finalColor;

void main() {
    vec4 baseCol = texelFetch(uPaletteAtlas, ivec2(clamp(fragPaletteIndex, 0, 255), max(fragPaletteRow, 0)), 0);
    float diffuse = max(dot(normalize(fragNormal), normalize(uLightDir)), 0.0);
    finalColor = vec4(baseCol.rgb * (0.62 + 0.38 * diffuse), baseCol.a);
}
