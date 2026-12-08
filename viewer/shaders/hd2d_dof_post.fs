#version 330

// P4-S04: HD-2D 用の深度 DoF。dof_post.fs を参考に、texelFetch と CoC 帯で
// 合焦面の画素を 1 bit も変えず、合焦スプライトの色が背景ボケへ滲まないようにする。
uniform sampler2D sceneColor;
uniform sampler2D sceneDepth;
uniform float zNear;          // 正射影カメラの near（m）
uniform float zFar;           // 正射影カメラの far（m）
uniform float focusDistM;     // カメラ面から合焦面までの距離（m）
uniform float focusBandM;     // CoC=0 で完全に素通しする合焦帯の半幅（m）
uniform float cocPxPerM;      // 合焦帯の外 1 m あたりの CoC 半径（描画画素）
uniform float maxCocPx;       // CoC 半径の上限（描画画素）
out vec4 finalColor;

const int TAPS = 24;

float linearDepth(float raw) { return zNear + raw * (zFar - zNear); }

float coc(float raw, float linear)
{
    if (raw >= 1.0) return maxCocPx;  // 背景のクリア色は最遠ボケとして扱う
    return clamp((abs(linear - focusDistM) - focusBandM) * cocPxPerM, 0.0, maxCocPx);
}

void main()
{
    ivec2 size = textureSize(sceneColor, 0);
    ivec2 p = ivec2(gl_FragCoord.xy);
    vec4 center = texelFetch(sceneColor, p, 0);
    float rawCenter = texelFetch(sceneDepth, p, 0).r;
    float linCenter = linearDepth(rawCenter);
    float cocCenter = coc(rawCenter, linCenter);
    // 合焦帯の画素は元の値をそのまま出す（sharp と DoF ON で完全一致させる）。
    if (cocCenter < 0.5) { finalColor = vec4(center.rgb, 1.0); return; }

    bool nearField = linCenter < focusDistM;
    vec3 sum = center.rgb;
    float weight = 1.0;
    for (int i = 0; i < TAPS; ++i)
    {
        // Vogel 螺旋で円盤を均一に標本化する。
        float r = sqrt((float(i) + 0.5) / float(TAPS));
        float a = float(i) * 2.39996323;
        vec2 offset = vec2(cos(a), sin(a)) * r * cocCenter;
        ivec2 q = clamp(p + ivec2(round(offset)), ivec2(0), size - 1);
        float dist = length(vec2(q - p));
        float rawSample = texelFetch(sceneDepth, q, 0).r;
        float linSample = linearDepth(rawSample);
        float cocSample = coc(rawSample, linSample);
        float w;
        if (linSample < linCenter - 0.5)
            // 手前の標本は自分の CoC がこの画素へ届く時だけ寄与する（合焦スプライトの後光を防ぐ）。
            w = cocSample >= dist ? 1.0 : 0.0;
        else
            // 前景ボケは合焦面の鋭い画素を取り込まない（スプライト縁の色滲みを防ぐ）。
            w = (nearField && cocSample < 0.5) ? 0.0 : 1.0;
        sum += texelFetch(sceneColor, q, 0).rgb * w;
        weight += w;
    }
    finalColor = vec4(sum / weight, 1.0);
}
