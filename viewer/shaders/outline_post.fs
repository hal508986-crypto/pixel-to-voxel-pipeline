#version 330

in vec2 fragTexCoord;
in vec4 fragColor;

uniform sampler2D texture0;
uniform vec2 texelSize;
uniform float outlineRadius;
uniform vec4 outlineColor;

out vec4 finalColor;

void main()
{
    vec4 center = texture(texture0, fragTexCoord);
    if (center.a > 0.5)
    {
        finalColor = center;
        return;
    }

    if (outlineRadius <= 0.01)
    {
        discard;
    }

    // Crisp 8-direction + 2-ring pixel-art silhouette outline (#120A16)
    float maxA = 0.0;
    int r = int(clamp(round(outlineRadius), 1.0, 3.0));
    for (int dy = -3; dy <= 3; ++dy)
    {
        if (abs(dy) > r) continue;
        for (int dx = -3; dx <= 3; ++dx)
        {
            if (abs(dx) > r) continue;
            if (dx == 0 && dy == 0) continue;
            // Octagonal pixel-art kernel (avoids boxy outer corners at radius >= 2)
            if (r >= 2 && (abs(dx) + abs(dy) > r + 1)) continue;
            float a = texture(texture0, fragTexCoord + vec2(float(dx), float(dy)) * texelSize).a;
            maxA = max(maxA, a);
        }
    }

    if (maxA > 0.5)
    {
        finalColor = outlineColor;
    }
    else
    {
        discard;
    }
}
