"""配布コピーのルートから再実行。上流・基準ZIPへの書き込みなし。"""
import argparse,subprocess,sys,os
from pathlib import Path
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--models-only',action='store_true')
    p.add_argument('--browser',action='store_true')
    p.add_argument('--quarter-viewer')
    args=p.parse_args()
    os.chdir(Path(__file__).resolve().parent)
    os.environ['OPENBLAS_NUM_THREADS']='1'
    def run(*cmd):subprocess.run(cmd,check=True)
    py=sys.executable
    run(py,'generate.py')
    if args.models_only:return
    run('node','validate.cjs')
    for name in ('measure','study','render','visual','pixels','coverage','media','frames','reproduce'):run(py,name+'.py')
    run('node','bundle.cjs')
    if args.quarter_viewer:run(py,'cpp_check.py',args.quarter_viewer)
    if args.browser:
        run('node','browser.cjs')
        run('node','single.cjs')
    run(py,'-m','unittest','test_game')
if __name__=='__main__':main()
