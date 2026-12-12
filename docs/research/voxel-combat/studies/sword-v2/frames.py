from render import *
from audit import load
import subprocess
reports={}
for f in [Path('showcase.mp4'),Path('slow.mp4'),*Path('reviews').glob('*.mp4')]:
    cmd=[ff.get_ffmpeg_exe(),'-v','error','-xerror','-i',str(f),'-progress','pipe:1','-f','null','-']
    progress=subprocess.check_output(cmd,text=True)
    frames=int([x for x in progress.splitlines() if x.startswith('frame=')][-1].split('=')[1])
    reports[f.as_posix()]=frames
total=sum(load('reviews/raster.json')['counts'].values())
assert reports['showcase.mp4']==total and reports['slow.mp4']==4*total
dump('reviews/decode.json',reports)
