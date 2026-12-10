"""iGPU で旗の比較 GIF と固定時刻の影・輪郭比較を撮影する。"""
import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image

from build_envfx_banner_e5b2 import OUT, build_banner, build_scenes
from run_envfx_e0_e1_bench import VIEWERS, run_viewer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--visual-dir', type=Path, default=OUT / 'visual_final')
    args = parser.parse_args()
    build_scenes(build_banner())
    visual = args.visual_dir
    visual.mkdir(parents=True, exist_ok=True)
    common = ['--ortho', '2.8', '--cam-target', '0,0.75,0', '--cam-yaw', '25', '--cam-pitch', '25',
              '--wind-impl', 'w1', '--wind-speed', '8']
    outline = ['--scene-outline', '--outline-mode', 'legacy']
    for name, scene, enabled, extra, count in (
        ('static', 'close_static.scene', False, ['--shadow', *outline], 1),
        ('off', 'close_wind.scene', False, ['--shadow', *outline], 1),
        ('wind', 'close_wind.scene', True, ['--shadow', *outline], 36),
        ('no_shadow', 'close_wind.scene', True, outline, 36),
        ('no_outline', 'close_wind.scene', True, ['--shadow'], 36),
        ('targets', 'close_wind.scene', True, ['--shadow', '--scene-outline', '--outline-mode', 'targets'], 1),
    ):
        folder = visual / name
        folder.mkdir(exist_ok=True)
        if any(folder.iterdir()):
            raise FileExistsError(folder)
        result = run_viewer(VIEWERS['igpu'], OUT / scene, enabled, *common, *extra,
                            '--capture-seq', count, '--capture-fps', 6, '--out-dir', folder, time=-1)
        (folder / 'viewer.log').write_bytes(result.stdout + result.stderr)
    files = {name: sorted((visual / name).glob('frame_*.png')) for name in
             ('static', 'off', 'wind', 'no_shadow', 'no_outline', 'targets')}
    assert [len(files[n]) for n in files] == [1, 1, 36, 36, 36, 1]
    read = lambda path: np.asarray(Image.open(path).convert('RGB'))
    static, off = (read(files[n][0]) for n in ('static', 'off'))
    wind = [read(p) for p in files['wind']]
    changed = lambda a, b: int(np.any(a != b, axis=2).sum())
    no_shadow = [read(p) for p in files['no_shadow']]
    no_outline = [read(p) for p in files['no_outline']]
    mask = lambda a, b: np.any(a != b, axis=2)
    stats = dict(off_changed_pixels=changed(static, off), wind_changed_pixels=max(changed(off, f) for f in wind),
                 shadow_changed_pixels=changed(wind[0], read(files['no_shadow'][0])),
                 legacy_outline_changed_pixels=changed(wind[0], read(files['no_outline'][0])),
                 shadow_mask_motion_pixels=max(int(np.count_nonzero(mask(wind[0], no_shadow[0]) != mask(a, b))) for a, b in zip(wind, no_shadow)),
                 outline_mask_motion_pixels=max(int(np.count_nonzero(mask(wind[0], no_outline[0]) != mask(a, b))) for a, b in zip(wind, no_outline)),
                 targets_vs_no_outline_pixels=changed(read(files['targets'][0]), no_outline[0]))
    (visual / 'comparison.json').write_text(json.dumps(stats, indent=2) + '\n', encoding='utf-8')
    images = [Image.fromarray(np.concatenate((off, frame), axis=1)) for frame in wind]
    images[0].save(visual / 'banner_calm_left_wind_right.gif', save_all=True, append_images=images[1:],
                   duration=167, loop=0)
    print(stats)
    assert stats['off_changed_pixels'] == 0 and stats['wind_changed_pixels'] > 0


if __name__ == '__main__':
    main()
