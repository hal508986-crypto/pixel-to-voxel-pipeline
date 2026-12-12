"""配布フォルダのコピー内で生成。元リポジトリへの書き込みはない。"""
from pathlib import Path
import argparse,os,subprocess,sys
from prop import props
from motion import blocking
from build import make
TAGS='R1 R2 R3 R4 same_A same_B same_C same_D fit_A fit_B fit_C fit_D final runtime fixed short long'.split()
def run(*args):subprocess.run(args,check=True)
def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--models-only',action='store_true')
    cli.add_argument('--browser',action='store_true')
    cli.add_argument('--quarter-viewer')
    args=cli.parse_args()
    os.chdir(Path(__file__).resolve().parent)
    for d in ['props','data','models','reviews','plates']:Path(d).mkdir(exist_ok=True)
    props();blocking()
    for t in TAGS:make(t)
    if args.models_only:return
    py=sys.executable
    run('node','validate.cjs')
    run(py,'audit.py',*TAGS);run(py,'analysis_game.py')
    run(py,'render.py');run(py,'stage.py','R1','R2','R3','R4')
    from stage import sequence,reel,FOCUS
    sequence('final')
    reel(['final'],'showcase.mp4',size=(1080,960))
    reel(['final'],'slow.mp4',slow=4,size=(960,864))
    reel(['R1','final'],'reviews/comparison.mp4',names=FOCUS,size=(1440,640))
    reel(['short','final','long'],'reviews/lengths.mp4',names=FOCUS,size=(1536,510))
    run(py,'visual.py')
    run('node','bundle.cjs')
    if args.quarter_viewer:run(py,'cpp_check.py',args.quarter_viewer)
    if args.browser:run('node','browser.cjs')
    run(py,'reproduce.py')
    run(py,'-m','unittest','test_game')
if __name__=='__main__':main()
