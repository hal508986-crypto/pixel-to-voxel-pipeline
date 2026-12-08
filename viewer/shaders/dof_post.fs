#version 330

in vec2 fragTexCoord;
in vec4 fragColor;

uniform sampler2D texture0;
uniform sampler2D depthTex;

uniform vec2 texelSize;
uniform int dofLevel;         // 0=OFF, 1=Low, 2=Mid, 3=High
uniform int isPerspective;    // 0=Orthographic (Quarter), 1=Perspective (TPS / FPS)
uniform float zNear;          // Active camera near clip (meters)
uniform float zFar;           // Active camera far clip (meters)
uniform float focusDistM;     // Distance from camera plane to focus target (meters)
uniform float focusBandM;     // Sharp zone half-width around focus target (meters)
uniform float focusRangeM;    // Distance from focus where blur reaches max (meters)
uniform float maxBlurPx;      // Max bokeh blur radius in pixels
uniform int enableHaze;       // 0=OFF, 1=ON subtle atmospheric depth haze
uniform vec3 hazeColor;       // Soft horizon / dark cavern fog tint

out vec4 finalColor;

// 12-tap Poisson disk offsets (unit radius) for smooth, artifact-free bokeh
const vec2 kPoisson[12] = vec2[12](
    vec2(-0.326212, -0.405810),
    vec2(-0.840144, -0.073580),
    vec2(-0.695914,  0.457137),
    vec2(-0.203345,  0.620716),
    vec2( 0.962340, -0.194983),
    vec2( 0.473434, -0.480026),
    vec2( 0.519456,  0.767022),
    vec2( 0.185461, -0.893124),
    vec2( 0.507431,  0.064425),
    vec2( 0.896420,  0.412458),
    vec2(-0.321940, -0.932615),
    vec2(-0.791559, -0.597710)
);

float linearDepthMeters(float d)
{
    if (isPerspective != 0)
    {
        float ndc = d * 2.0 - 1.0;
        return (2.0 * zNear * zFar) / max(0.0001, zFar + zNear - ndc * (zFar - zNear));
    }
    return zNear + d * (zFar - zNear);
}

float computeCoC(float d, float linM)
{
    if (d >= 0.9998) return 0.72;
    float signedDistM = linM - focusDistM;
    // Slight asymmetry: foreground blurs slightly softer so near framing stays gentle
    float distM = (signedDistM < 0.0) ? (-signedDistM * 0.85) : signedDistM;
    float t = clamp((distM - focusBandM) / max(0.01, focusRangeM - focusBandM), 0.0, 1.0);
    return t * t * (3.0 - 2.0 * t);
}

void main()
{
    vec4 centerCol = texture(texture0, fragTexCoord);
    float centerDepth = texture(depthTex, fragTexCoord).r;
    float centerLinM = linearDepthMeters(centerDepth);

    vec3 outRgb = centerCol.rgb;

    if (dofLevel > 0 && maxBlurPx > 0.05)
    {
        float centerCoC = computeCoC(centerDepth, centerLinM);
        if (centerCoC > 0.01)
        {
            float radPx = centerCoC * maxBlurPx;
            vec3 acc = centerCol.rgb;
            float wSum = 1.0;

            for (int i = 0; i < 12; ++i)
            {
                vec2 uv = clamp(fragTexCoord + kPoisson[i] * texelSize * radPx, vec2(0.001), vec2(0.999));
                float sDepth = texture(depthTex, uv).r;
                float sLinM = linearDepthMeters(sDepth);
                float sCoC = computeCoC(sDepth, sLinM);
                // Prevent sharp in-focus hero unit from bleeding into blurry background
                float w = (sLinM < centerLinM - 0.15) ? sCoC : max(sCoC, centerCoC * 0.45);
                w = max(w, 0.05);
                acc += texture(texture0, uv).rgb * w;
                wSum += w;
            }
            outRgb = acc / wSum;
        }
    }

    if (enableHaze != 0 && centerDepth < 0.9998)
    {
        float behindM = max(0.0, centerLinM - focusDistM - focusBandM);
        float hazeSpan = (isPerspective != 0) ? 28.0 : 46.0;
        float hazeMax  = (isPerspective != 0) ? 0.55 : 0.24;
        float hazeAmt = clamp(behindM / hazeSpan, 0.0, hazeMax);
        outRgb = mix(outRgb, hazeColor, hazeAmt);
    }

    finalColor = vec4(outRgb, 1.0);
}
