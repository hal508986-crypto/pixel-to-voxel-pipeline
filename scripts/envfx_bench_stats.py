"""E5b-0 の計測統計（ブロック単位の交互計測・ブートストラップ・パス別整合・メタデータ）。

フレームを独立標本として扱わず、ABBA / BAAB の「ブロック」を統計の単位にする。
百分位は C++ 側（hd2d::percentile）と同じ最近傍順位法。
"""

import csv
import math
import platform
import random
import subprocess

# 描画パスの区分（C++ の envfx::PassId と同じ順序）。
PASS_NAMES = ("shadow", "terrain", "vegetation", "units", "vfx", "post", "final", "outline_mask", "outline_filter")

REQUIRED_METADATA_KEYS = (
    "gl_vendor", "gl_renderer", "gl_version", "driver_version", "cpu", "ram_gb", "power_plan",
    "resolution", "vsync", "fps_limit", "dgpu_inference", "timestamp_bits", "os",
)

# 両側 95% の t 臨界値（自由度 1〜30。それ以降は正規近似）。
_T95 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160,
        2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056,
        2.052, 2.048, 2.045, 2.042)


def percentile(values, p):
    """最近傍順位法の百分位（p は 0〜100）。空なら 0。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = math.ceil(p / 100.0 * len(ordered))
    return ordered[min(max(rank, 1), len(ordered)) - 1]


def mean(values):
    return sum(values) / len(values)


def stdev(values):
    if len(values) < 2:
        return 0.0
    m = mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))


def frame_stats(values):
    """samples / avg / p50 / p95 / p99 / max / low1_fps（C++ の summarize と同じ定義）。"""
    if not values:
        return dict(samples=0, avg=0.0, p50=0.0, p95=0.0, p99=0.0, max=0.0, low1_fps=0.0)
    ordered = sorted(values)
    worst = max(1, math.ceil(len(ordered) * 0.01))
    slow = mean(ordered[-worst:])
    return dict(samples=len(ordered), avg=mean(ordered), p50=percentile(ordered, 50),
                p95=percentile(ordered, 95), p99=percentile(ordered, 99), max=ordered[-1],
                low1_fps=1000.0 / slow if slow > 0 else 0.0)


def max_consecutive_over(values, limit):
    """limit を超えたフレームが連続した最長の長さ。"""
    best = run = 0
    for value in values:
        run = run + 1 if value > limit else 0
        best = max(best, run)
    return best


def window_means(values, size):
    """重ならない size フレームごとの平均。パイプラインでフレームが塊で完了しても、持続周期は壊れない。"""
    return [mean(values[i:i + size]) for i in range(0, len(values) - size + 1, size)]


CPU_WORK_COLUMNS = ("cpu_collect", "cpu_wind", "cpu_sim", "cpu_shadow", "cpu_main", "cpu_post")


def cpu_active_ms(row):
    """CPU が実際に仕事をした時間（スワップと fence の待ちは含めない）。"""
    return sum(float(row[key]) for key in CPU_WORK_COLUMNS)


def frame_cost_ms(row):
    """待ちに依存しないフレーム費用 = max(CPU の仕事, GPU 時間)。締め切り超過の下限見積もり。"""
    return max(cpu_active_ms(row), float(row["gpu_ms"]))


def pacing_gate(frame, swap, deadline=16.67):
    """ペーシングの記録（壁時計の frame_ms）。承認待ちのゲートの値を、判定はせず事実として出す。

    over_33ms は 33.33 ms（30 fps の締め切り）を超えた停止の回数、over_50ms は 50 ms 超。
    max_consecutive_over_deadline は、frame_ms が deadline を連続して超えた最長のフレーム数。
    """
    base = frame_stats(frame)
    return dict(frame_p50=base["p50"], frame_p95=base["p95"], frame_p99=base["p99"], frame_max=base["max"],
                over_33ms=sum(v > 33.33 for v in frame), over_50ms=sum(v > 50.0 for v in frame),
                max_consecutive_over_deadline=max_consecutive_over(frame, deadline),
                swap_max=max(swap) if swap else 0.0, samples=len(frame))


def gpu_periods(rows):
    """GPU タイムライン上の連続フレームの開始時刻の差（ms）。

    CPU の待ちやドライバの塊での解放に依存しない「提示されるフレーム間隔」の代理。
    GPU が律速なら ≒ GPU 時間、CPU が律速なら GPU の空きを含めた間隔になる。
    """
    ordered = sorted((r for r in rows if int(r["keep"]) and float(r.get("gpu_t0_ms", -1)) >= 0),
                     key=lambda r: int(r["frame"]))
    return [float(b["gpu_t0_ms"]) - float(a["gpu_t0_ms"])
            for a, b in zip(ordered, ordered[1:]) if int(b["frame"]) == int(a["frame"]) + 1]


def abba_schedule(blocks):
    """ABBA と BAAB を交互に並べた blocks 個のブロック（各ブロックは 4 区間）。"""
    if blocks < 1:
        raise ValueError("blocks must be positive")
    return [("A", "B", "B", "A") if i % 2 == 0 else ("B", "A", "A", "B") for i in range(blocks)]


def _stat(values, name):
    if name == "mean":
        return mean(values) if values else 0.0
    return percentile(values, float(name.lstrip("p")))


def block_pair_diffs(rows, metric, stat="p95"):
    """ブロックごとの (B 区間の stat の平均) − (A 区間の stat の平均)。

    keep=0（切り替え直後の捨てフレーム）は除く。区間ごとに stat を出してからブロック内で平均する。
    """
    segments = {}
    for row in rows:
        if not int(row["keep"]):
            continue
        segments.setdefault((int(row["block"]), int(row["seg"]), row["cond"]), []).append(float(row[metric]))
    per_block = {}
    for (block, _seg, cond), values in segments.items():
        per_block.setdefault(block, {"A": [], "B": []})[cond].append(_stat(values, stat))
    diffs = []
    for block in sorted(per_block):
        a, b = per_block[block]["A"], per_block[block]["B"]
        if a and b:
            diffs.append(mean(b) - mean(a))
    return diffs


def bootstrap_ci(diffs, n_boot=10000, alpha=0.05, seed=0):
    """ブロック差の平均に対するパーセンタイル・ブートストラップ区間（ブロックを単位に再標本化）。"""
    if not diffs:
        raise ValueError("no block differences")
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(mean([diffs[rng.randrange(n)] for _ in range(n)]) for _ in range(n_boot))
    low = means[int(math.floor(alpha / 2 * n_boot))]
    high = means[min(n_boot - 1, int(math.ceil((1 - alpha / 2) * n_boot)) - 1)]
    return dict(mean=mean(diffs), low=low, high=high, blocks=n, sd=stdev(diffs), alpha=alpha, n_boot=n_boot)


def t_ci(diffs, alpha=0.05):
    """ブロック差の平均に対する t 区間（両側 95%）。ブロック数が少ない（10 前後）ときは、こちらを正とする。

    パーセンタイル・ブートストラップは、ブロック数が少ないと標本の分散を過小に見積もり、区間が楽観的（t 区間より約 20% 狭い）になる。
    BCa も n=10 では加速度の推定が不安定なので採らない。自由度 30 超は正規近似（1.96）。
    """
    n = len(diffs)
    if n < 2:
        raise ValueError("t interval needs at least two blocks")
    if alpha != 0.05:
        raise ValueError("only the 95% interval is tabulated")
    t = _T95[n - 2] if n - 1 <= len(_T95) else 1.96
    sd = stdev(diffs)
    half = t * sd / math.sqrt(n)
    centre = mean(diffs)
    return dict(mean=centre, low=centre - half, high=centre + half, blocks=n, sd=sd, alpha=alpha, t=t)


def required_blocks(diffs, half_width):
    """半幅 half_width の 95% 信頼区間に必要な最小ブロック数。(t(n-1) * sd)^2 <= n * h^2 を満たす最小の n（>= 2）。"""
    sd = stdev(diffs)
    n = 2
    while n < 10000:
        t = _T95[n - 2] if n - 1 <= len(_T95) else 1.96
        if (t * sd) ** 2 <= n * half_width ** 2:
            return n
        n += 1
    return n


def check_pass_consistency(rows, tol=0.05):
    """パス別 GPU 時間の合計と、独立に測った全体 GPU 時間（TIME_ELAPSED）の比が ±tol に収まるか。"""
    total = sum(float(row["gpu_ms"]) for row in rows)
    passes = sum(float(row[f"pass_{name}_ms"]) for row in rows for name in PASS_NAMES)
    ratio = passes / total if total > 0 else 0.0
    return dict(ok=abs(ratio - 1.0) <= tol, ratio=ratio, tolerance=tol, frames=len(rows))


def compare_cpu_sections(unbounded, limited, tolerance=0.2, floor=0.05):
    """in-flight 無制限と制限ありの CPU 区間（p95）を並べる。

    記録の方針（E5b-0 第2回検品 N4）: CPU 費用は 2 条件で分けて記録する。
      (1) 純粋な費用 = in-flight 0 またはスピン待ち、(2) 製品設定（in-flight あり）での費用。
    in-flight 3 では、GL を呼ばない区間（cull）も呼ぶ区間（main）も同じ比で膨らむ。
    原因は GL の暗黙の待ちではなく、fence でスリープしている間の CPU クロック低下と推定される
    （スピン待ちにすると戻る。クロックそのものは未測定）。この表は区間ごとの膨張の有無を並べるだけで、原因は判定しない。
    inflated: 制限ありの p95 が、無制限の p95 の (1 + tolerance) 倍かつ floor ms を超えて増えたとき True。
    """
    table = []
    for name, base in unbounded.items():
        if name not in limited:
            continue
        a, b = base["p95"], limited[name]["p95"]
        table.append(dict(section=name, unbounded=a, limited=b, delta=b - a,
                          inflated=(b - a) > floor and b > a * (1.0 + tolerance)))
    return table


CPU_SECTIONS = ("collect", "wind", "sim", "shadow", "main", "cull", "vbo", "post", "swap", "sync",
                # E5b-1: 風の CPU 計算と VBO 更新。shadow / main の区間の内数なので CPU_WORK_COLUMNS には足さない
                "windcalc", "windupload")


def summarize_rows(rows, deadline=16.67, window=10, seed=0):
    """1 回の実行のトレースから、ゲート判定に使う事実をまとめる。

    gpu         : フレームごとの GPU 時間（GL_TIME_ELAPSED。描画キューの待ちに依存しない）
    frame       : CPU から見たフレーム間隔（キューの待ちを含む。fence で上限を決めた条件で読む）
    window10    : 10 フレームごとの平均の周期（塊で完了しても壊れない持続周期）
    cost        : max(CPU の仕事, GPU) のフレーム費用
    segment_gpu_p95 : 区間（seg）ごとの GPU p95 を単位にした平均と信頼区間
    """
    kept = [r for r in rows if int(r["keep"]) and float(r["gpu_ms"]) >= 0]
    gpu = [float(r["gpu_ms"]) for r in kept]
    frame = [float(r["frame_ms"]) for r in kept]
    cost = [frame_cost_ms(r) for r in kept]
    with_passes = [r for r in kept if all(float(r[f"pass_{n}_ms"]) >= 0 for n in PASS_NAMES)]
    segments = {}
    for r in kept:
        segments.setdefault(int(r["seg"]), []).append(float(r["gpu_ms"]))
    seg_p95 = [percentile(v, 95) for _, v in sorted(segments.items())]
    passes = None
    if with_passes:
        passes = {n: dict(mean=mean([float(r[f"pass_{n}_ms"]) for r in with_passes]),
                          p95=percentile([float(r[f"pass_{n}_ms"]) for r in with_passes], 95))
                  for n in PASS_NAMES}
    measured = [r for r in rows if int(r["block"]) >= 0]  # 測定区間（ABBA の捨てフレームを含む。ウォームアップは除く）
    return dict(
        frames=len(kept),
        measured_frames=len(measured),
        duration_s=sum(float(r["frame_ms"]) for r in measured) / 1000.0,
        gpu=frame_stats(gpu), frame=frame_stats(frame), cost=frame_stats(cost),
        window10=frame_stats(window_means(frame, window)),
        gpu_period=frame_stats(gpu_periods(kept)),
        cpu_active=frame_stats([cpu_active_ms(r) for r in kept]),
        cpu_sections={k: frame_stats([float(r.get(f"cpu_{k}", 0.0)) for r in kept]) for k in CPU_SECTIONS},
        passes=passes,
        pass_check=check_pass_consistency(with_passes) if with_passes else None,
        segment_gpu_p95=bootstrap_ci(seg_p95, seed=seed) if seg_p95 else None,
        # 旧名 max_consecutive_over_deadline は cost（max(CPU, GPU)）版で、壁時計の停止を見落とす。名前を改めた。
        max_consecutive_over_cost_deadline=max_consecutive_over(cost, deadline),
        gate=dict(
            # GPU 予算: 待ちに依存しない持続スループット。
            gpu_budget=dict(gpu_p95=frame_stats(gpu)["p95"], gpu_p99=frame_stats(gpu)["p99"],
                            period_p95=frame_stats(gpu_periods(kept))["p95"],
                            period_p99=frame_stats(gpu_periods(kept))["p99"]),
            # ペーシング: 壁時計。fence 上限・FPS 上限の条件ごとに読む。
            pacing=pacing_gate(frame, [float(r["cpu_swap"]) for r in kept], deadline)),
        inflight_max=max((int(r["inflight"]) for r in kept), default=0),
    )


def load_trace(path):
    """C++ が書いたフレームごとの CSV を読む（数値列は float / int に変換）。"""
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        for name in PASS_NAMES:  # 輪郭線の区分を足す前の古いトレースは、その列を 0 として読む
            row.setdefault(f"pass_{name}_ms", "0.0")
        row.setdefault("cpu_windcalc", "0.0")   # E5b-1 より前のトレースには無い列
        row.setdefault("cpu_windupload", "0.0")
        for key, value in row.items():
            if key == "cond":
                continue
            row[key] = float(value) if "." in value or "e" in value.lower() else int(value)
    return rows


def _powershell(command):
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + command],
            capture_output=True, timeout=30)
        return done.stdout.decode("utf-8", errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def collect_metadata(gl, dgpu_inference="none"):
    """C++ の出力（GL 文字列・解像度・VSync 等）に、OS 側で取れる情報を足す。取れない値は "unknown"。"""
    system = _powershell(
        "$c=Get-CimInstance Win32_Processor|Select -First 1;"
        "$m=[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1);"
        "$g=Get-CimInstance Win32_VideoController|?{$_.Name -like '*Intel*'}|Select -First 1;"
        "$p=(powercfg /getactivescheme) -replace '^.*: ','';"
        "\"$($c.Name)|$m|$($g.DriverVersion)|$p\"").split("|")
    system += ["unknown"] * (4 - len(system))
    meta = dict(gl)
    meta.update(cpu=system[0] or "unknown", ram_gb=system[1] or "unknown",
                driver_version=system[2] or "unknown", power_plan=system[3] or "unknown",
                dgpu_inference=dgpu_inference, os=platform.platform())
    return meta


def validate_metadata(meta):
    missing = [key for key in REQUIRED_METADATA_KEYS if key not in meta]
    if missing:
        raise ValueError("missing metadata keys: " + ", ".join(missing))
    return meta
