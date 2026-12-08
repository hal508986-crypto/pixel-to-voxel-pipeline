#version 330

in vec2 fragTexCoord;
in vec4 fragColor;

uniform sampler2D texture0;
uniform vec2 texelSize;
uniform float outlineRadius;
uniform vec4 outlineColor;
uniform int outlineOnly;

out vec4 finalColor;

void main()
{
    vec4 center = texture(texture0, fragTexCoord);
    if (center.a > 0.5)
    {
        if (outlineOnly != 0) discard;
        finalColor = center;
        return;
    }

    if (outlineRadius <= 0.01)
    {
        discard;
    }

    // Crisp 8-direction + 2-ring pixel-art silhouette outline (#120A16) with early-exit on first opaque neighbor
    int r = int(clamp(round(outlineRadius), 1.0, 3.0));
    for (int dy = -r; dy <= r; ++dy)
    {
        for (int dx = -r; dx <= r; ++dx)
        {
            if (dx == 0 && dy == 0) continue;
            // Octagonal pixel-art kernel (avoids boxy outer corners at radius >= 2)
            if (r >= 2 && (abs(dx) + abs(dy) > r + 1)) continue;
            if (texture(texture0, fragTexCoord + vec2(float(dx), float(dy)) * texelSize).a > 0.5)
            {
                finalColor = outlineColor;
                return;
            }
        }
    }
    discard;
}
