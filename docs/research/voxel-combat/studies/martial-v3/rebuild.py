"""同梱の正式素体から再生成。既存の研究リポジトリには書き込まない。"""
import sys,subprocess,hashlib,argparse,os
from pathlib import Path
from motion import build
def run(*args):
    subprocess.run(args,check=True)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--models-only',action='store_true')
    parser.add_argument('--browser',action='store_true')
    parser.add_argument('--quarter-viewer',type=Path)
    args=parser.parse_args()
    os.chdir(Path(__file__).resolve().parent)
    for name in ['models','data','plates','reviews']:Path(name).mkdir(exist_ok=True)
    source=Path('input/voxel_base3h_ref.glb')
    assert hashlib.sha256(source.read_bytes()).hexdigest()=='1b5c7b4305480a4ded5e560e2b8f3a74f88b58aff3c6028421863d84140e9b05'
    tags='R1 R2 R3 R4 fixed final runtime split scale mixed subtle single extreme smooth step tuned_fixed tuned_split tuned_scale tuned_mixed'.split()
    build('blocking',True)
    for tag in tags:build(tag)
    if args.models_only:return
    py=sys.executable
    run('node','validate.cjs')
    run(py,'audit.py',*tags)
    run(py,'render.py','blocking',*tags[:4],'final')
    run(py,'sequence.py',*tags[:4],'final')
    run(py,'evidence.py','matrix','video')
    run(py,'raster.py')
    run('node','bundle.cjs')
    if args.quarter_viewer:run(py,'cpp_capture.py',str(args.quarter_viewer))
    if args.browser:
        run('node','browser_test.cjs')
        run('node','playback.cjs')
    run(py,'-m','unittest','test_study')
if __name__=='__main__':main()
