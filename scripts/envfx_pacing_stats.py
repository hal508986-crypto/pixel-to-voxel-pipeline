"""E5b-P のペーシング集計（ストレス試験の停止判定・46 ms の群れ・3 本立てゲート・CPU 費用の切り分け）。

百分位とフレーム統計は envfx_bench_stats（E5b-0）と同じ定義を使う。
ここは「事実を数える」層で、合否の最終判断は呼び出し側（親）が行う。ただし計画 §3-8 で承認された基準は関数に書き出してある。
"""

import envfx_bench_stats as stats

# ストレス試験の停止判定（計画 §3-8）: GPU p50 の 2.5 倍を超える、または 100 ms を超えるフレーム。
STOP_RATIO = 2.5
STOP_ABS_MS = 100.0
# 46 ms の群れ（N3）: 期待フレーム長の 1.8 倍以上のフレーム。停止判定とは別に数える。
CLUSTER_RATIO = 1.8
# ゲート 2: 60 フレーム窓（周期 2・3・4 の公倍数）の平均。
GATE_WINDOW = 60
# ゲート 3 の基準。
GATE3_P99_MS = 17.5
GATE3_STALL_MS = 33.33
# ゲート 1 / 2 の基準。
GATE_P95_MS = 15.0
GATE_P99_MS = 16.67


def is_stop(frame_ms, gpu_p50):
    """ストレス試験の停止か（GPU p50 の 2.5 倍超、または 100 ms 超）。"""
    return frame_ms > STOP_RATIO * gpu_p50 or frame_ms > STOP_ABS_MS


def stop_count(frames, gpu_p50):
    return sum(is_stop(v, gpu_p50) for v in frames)


def expected_frame_ms(gpu_p50, fps_cap):
    """期待されるフレーム長 = max(GPU 時間の中央値, FPS 上限の周期)。FPS 上限 0 は周期なし。"""
    return max(gpu_p50, 1000.0 / fps_cap if fps_cap > 0 else 0.0)


def cluster_report(frames, expected_ms, ratio=CLUSTER_RATIO, limit=20):
    """期待長の ratio 倍以上のフレーム（= GPU の完了報告が 1 フレーム分遅れて 2 倍の長さになったもの）。

    停止判定（stop_count）とは別の指標。stop は「GPU p50 の 2.5 倍超または 100 ms 超」、これは「約 2 倍」の群れを数える。
    """
    index = [i for i, v in enumerate(frames) if v >= ratio * expected_ms]
    return dict(count=len(index), first=index[0] if index else None, last=index[-1] if index else None,
                indexes=index[:limit], expected_ms=expected_ms, ratio=ratio, threshold_ms=ratio * expected_ms)


def window_mean_p95(frames, window=GATE_WINDOW):
    """壁時計 frame_ms を重ならない window フレームで平均したときの p95。窓に満たなければ None。"""
    means = stats.window_means(frames, window)
    return stats.percentile(means, 95) if means else None


def gate1(gpu_p95, gpu_p99, period_p95, period_p99):
    """GPU 予算: GPU 時間と GPU 周期の両方が p95 ≤ 15 ms かつ p99 ≤ 16.67 ms。"""
    ok = (gpu_p95 <= GATE_P95_MS and gpu_p99 <= GATE_P99_MS and period_p95 <= GATE_P95_MS and period_p99 <= GATE_P99_MS)
    return dict(passed=ok, gpu_p95=gpu_p95, gpu_p99=gpu_p99, period_p95=period_p95, period_p99=period_p99)


def gate2(frames, window=GATE_WINDOW):
    """CPU を含むスループット: 60 フレーム窓平均の p95 ≤ 15 ms。"""
    value = window_mean_p95(frames, window)
    return dict(passed=value is not None and value <= GATE_P95_MS, window=window, window_mean_p95=value,
                windows=len(stats.window_means(frames, window)))


def gate3(frames):
    """フレームごとのペーシング: frame p99 ≤ 17.5 ms、33.33 ms を超えるフレームが 0 回。"""
    base = stats.frame_stats(frames)
    over = sum(v > GATE3_STALL_MS for v in frames)
    return dict(passed=bool(frames) and base["p99"] <= GATE3_P99_MS and over == 0, frame_p50=base["p50"],
                frame_p95=base["p95"], frame_p99=base["p99"], frame_max=base["max"], over_33ms=over, samples=base["samples"])


def stress_report(frames, gpu_p50, fps_cap):
    """ストレス試験（停止判定と、46 ms の群れの回数を別々に出す）。"""
    expected = expected_frame_ms(gpu_p50, fps_cap)
    return dict(stops=stop_count(frames, gpu_p50), stop_threshold_ms=min(STOP_RATIO * gpu_p50, STOP_ABS_MS) if gpu_p50 else STOP_ABS_MS,
                cluster=cluster_report(frames, expected), frames=len(frames), gpu_p50=gpu_p50, fps_cap=fps_cap)


# C4: 計測の汚染（表示の周期にスワップが同期してブロックし、frame・GPU の値が伸びる状態）の無効判定。
VALIDITY_GPU_BOUND_RATIO = 1.3     # frame p50 が GPU p50 の 1.3 倍以内なら GPU 律速（待ちではない）
VALIDITY_CAP_MARGIN = 1.15         # FPS 上限の周期に対する余裕（低い上限の待ちの誤差 +8% は正当）
VALIDITY_UNCAPPED_FRAME_MS = 17.5  # 上限なしの frame p50 の上限（GPU 律速を除く）
VALIDITY_UNCAPPED_SWAP_MS = 3.0    # 上限なしで cpu_swap p50 がこれを超えるのは、スワップが表示にブロックされている


def run_validity(rows, fps_cap, swap_interval=None):
    """1 回の実行（keep=1 の行）が計測として有効かを判定する（E5b-P 検品 C4）。

    張り付いた状態（約 29 Hz に同期）の特徴は、frame p50 が約 30 ms、GPU p50 も 18 ms に伸び、cpu_swap が 16〜25 ms、fence の待ちがほぼ 0。
    GPU 律速の正当な実行（木 900 本: frame p50 25 ms ≒ GPU p50 24 ms、swap ≒ 1 ms、fence の待ち 23 ms）は有効とする。
    - swap interval が 0 でない（VSync あり）と分かっていれば無効。取得できない（None / -1）なら判定しない。
    - 上限なし: frame p50 > max(17.5 ms, GPU p50 × 1.3) または cpu_swap p50 > 3 ms なら無効。
    - 上限あり: frame p50 > max(周期 × 1.15, GPU p50 × 1.3) または cpu_swap p50 > 周期 × 1.15 なら無効（後者は C4-a。GPU 律速のシーンでの張り付きを拾う）。
    """
    kept = [r for r in rows if int(r.get("keep", 1))]
    frames = [float(r["frame_ms"]) for r in kept]
    gpu = [float(r["gpu_ms"]) for r in kept if float(r["gpu_ms"]) >= 0]
    swaps = [float(r["cpu_swap"]) for r in kept]
    frame_p50 = stats.percentile(frames, 50) if frames else 0.0
    gpu_p50 = stats.percentile(gpu, 50) if gpu else 0.0
    swap_p50 = stats.percentile(swaps, 50) if swaps else 0.0
    reasons = []
    if swap_interval is not None and swap_interval >= 0 and swap_interval != 0:
        reasons.append(f"swap interval {swap_interval}（VSync あり）")
    gpu_bound_limit = gpu_p50 * VALIDITY_GPU_BOUND_RATIO
    if fps_cap and fps_cap > 0:
        limit = max(1000.0 / fps_cap * VALIDITY_CAP_MARGIN, gpu_bound_limit)
        if frame_p50 > limit:
            reasons.append(f"frame p50 {frame_p50:.1f} ms が上限 {limit:.1f} ms を超える（FPS 上限 {fps_cap}）")
        # C4-a: GPU p50 が約 23 ms を超えるシーンでは上の閾値が張り付き（frame p50 約 30 ms）を上回るので、
        # スワップが周期より長くブロックされている（cpu_swap p50 > 周期 × 1.15）ことでも無効にする（OR 条件）。
        cap_swap_limit = 1000.0 / fps_cap * VALIDITY_CAP_MARGIN
        if swap_p50 > cap_swap_limit:
            reasons.append(f"cpu_swap p50 {swap_p50:.1f} ms が周期 × {VALIDITY_CAP_MARGIN} = {cap_swap_limit:.1f} ms を超える（表示にブロックされている）")
    else:
        limit = max(VALIDITY_UNCAPPED_FRAME_MS, gpu_bound_limit)
        if frame_p50 > limit:
            reasons.append(f"frame p50 {frame_p50:.1f} ms が上限 {limit:.1f} ms を超える（上限なし）")
        if swap_p50 > VALIDITY_UNCAPPED_SWAP_MS:
            reasons.append(f"上限なしなのに cpu_swap p50 {swap_p50:.1f} ms（表示にブロックされている）")
    return dict(valid=not reasons, reasons=reasons, frame_p50=frame_p50, gpu_p50=gpu_p50, swap_p50=swap_p50,
                swap_interval=swap_interval, fps_cap=fps_cap)


def cpu_cost_split(pure_rows, product_rows):
    """CPU 費用を 2 条件に分ける（E5b-0 第2回検品 N4 の記録方針。C1 で定義を訂正）。

    pure    : 「FPS 上限 0 ＋ スピン待ち」（スリープがどこにも無い条件）での cpu_active（純粋な費用）。
              in-flight 0 でも FPS 上限の待ちでスリープすると、GL を呼ばない区間まで約 4 倍に膨らむので、純粋な費用にならない。
    product : 製品設定（FPS 上限の待ち・fence の待ちでスリープする）での cpu_active
    inflation_p99 = product − pure。製品設定で CPU 区間が膨らむかの事実。原因はここでは判定しない。
    """
    pure = stats.frame_stats([stats.cpu_active_ms(r) for r in pure_rows])
    product = stats.frame_stats([stats.cpu_active_ms(r) for r in product_rows])
    return dict(pure=pure, product=product,
                inflation={k: product[k] - pure[k] for k in ("p50", "p95", "p99", "max", "avg")})


def display_latency_estimate(frame_mean_ms, inflight_mean):
    """入力から表示までの遅延の目安（ms）= キューの深さ × フレーム時間。測定値ではなく見積もり。

    キューの深さは「CPU が投入済みで GPU が未完了のフレーム数」の平均 + 現在組み立てているフレーム 1。
    """
    return (inflight_mean + 1.0) * frame_mean_ms


def run_summary(rows, fps_cap, *, gpu_p50=None, skip=0):
    """トレース行（keep=1）から、3 本のゲートと停止・群れをまとめる。skip>0 は先頭のフレームを除く（参考）。"""
    kept = [r for r in rows if int(r["keep"])][skip:]
    frames = [float(r["frame_ms"]) for r in kept]
    gpu = [float(r["gpu_ms"]) for r in kept if float(r["gpu_ms"]) >= 0]
    p50 = gpu_p50 if gpu_p50 is not None else stats.percentile(gpu, 50)
    periods = stats.gpu_periods(kept)
    fs_gpu = stats.frame_stats(gpu)
    fs_period = stats.frame_stats(periods)
    return dict(
        frames=len(frames), duration_s=sum(frames) / 1000.0, skip=skip,
        gate1=gate1(fs_gpu["p95"], fs_gpu["p99"], fs_period["p95"], fs_period["p99"]),
        gate2=gate2(frames), gate3=gate3(frames), stress=stress_report(frames, p50, fps_cap),
        cpu_active=stats.frame_stats([stats.cpu_active_ms(r) for r in kept]),
        cpu_sync=stats.frame_stats([float(r["cpu_sync"]) for r in kept]),
        inflight_mean=stats.mean([float(r["inflight"]) for r in kept]) if kept else 0.0,
        inflight_max=max((int(r["inflight"]) for r in kept), default=0),
        frame_mean_ms=stats.mean(frames) if frames else 0.0,
        latency_estimate_ms=display_latency_estimate(stats.mean(frames), stats.mean([float(r["inflight"]) for r in kept])) if kept else 0.0)
