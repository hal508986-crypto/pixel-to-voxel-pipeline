"""麦の固定カメラ比較を既存ビューアーで撮影する。"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from build_envfx_wheat_e5b2 import ROOT, build_scenes, build_wheat
from run_envfx_e0_e1_bench import VIEWERS, run_viewer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--visual-dir', type=Path, required=True)
    visual = parser.parse_args().visual_dir.resolve()
    if not visual.is_relative_to(ROOT.resolve()):
        parser.error('--visual-dir はプロジェクト内に指定してください')
    visual.mkdir(parents=True, exist_ok=False)
    build_scenes(build_wheat(visual), visual)
    common = ['--ortho', '2.8', '--cam-target', '1.5,0.2,1.5', '--cam-yaw', '35', '--cam-pitch', '30',
              '--shadow', '--scene-outline', '--outline-mode', 'legacy', '--wind-impl', 'w1']
    for name, scene, enabled, speed in (('static', 'close_static.scene', False, 8),
                                         ('off', 'close_wind.scene', False, 8),
                                         ('wind', 'close_wind.scene', True, 8)):
        folder = visual / name
        folder.mkdir(exist_ok=True)
        if any(folder.iterdir()):
            raise FileExistsError(folder)
        result = run_viewer(VIEWERS['igpu'], visual / scene, enabled, *common, '--wind-speed', speed,
                            '--capture-seq', 72 if name == 'wind' else 1, '--capture-fps', 12,
                            '--out-dir', folder, time=-1)
        (folder / 'viewer.log').write_bytes(result.stdout + result.stderr)
    files = {name: sorted((visual / name).glob('frame_*.png')) for name in ('static', 'off', 'wind')}
    assert [len(files[n]) for n in files] == [1, 1, 72]
    read = lambda path: np.asarray(Image.open(path).convert('RGB'))
    static, off = (read(files[n][0]) for n in ('static', 'off'))
    wind = [read(p) for p in files['wind']]
    stats = dict(off_changed_pixels=int(np.any(static != off, axis=2).sum()),
                 wind_changed_pixels=max(int(np.any(off != frame, axis=2).sum()) for frame in wind))
    (visual / 'comparison.json').write_text(json.dumps(stats, indent=2) + '\n', encoding='utf-8')
    images = [Image.fromarray(np.concatenate((off, frame), axis=1)) for frame in wind]
    images[0].save(visual / 'wheat_calm_left_wind_right.gif', save_all=True, append_images=images[1:],
                   duration=80, loop=0)
    print(stats)
    assert stats['off_changed_pixels'] == 0 and stats['wind_changed_pixels'] > 0


if __name__ == '__main__':
    main()
