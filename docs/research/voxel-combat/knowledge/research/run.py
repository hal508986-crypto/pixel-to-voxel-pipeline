"""展開済みの原本と保存済みZIPから集計を作り直す。"""
from paths import *
import subprocess
if not __debug__:raise RuntimeError('assert が必要です')
Path('figures').mkdir(exist_ok=True)
def run(*args):
    subprocess.run([sys.executable,'-B',*args],check=True)
for step in ['inventory','analyze','phases','angles','sensitivity','contracts','media','curves','replay','evidence','chart']:
    print(step,flush=True)
    run('research/'+step+'.py')
from PIL import Image
with Image.open('figures/frames.png') as im:
    im.resize((660,810),Image.Resampling.LANCZOS).save('figures/small.png')
m=roots['M']/'models'
for yaw,name in [('-52','pair'),('52','reverse')]:
    run(SK/'scripts/compare.py',m/'R1.glb',m/'final.glb','Martial_Punch','figures/'+name+'.png','5','6','7','8','9','--height','96','--yaw',yaw)
run(SK/'scripts/inspect_pose.py',m/'final.glb','Martial_Punch','Hand_L','7','--height','96','--out','figures/hand.png')
run('-m','unittest','discover','-s',SK/'tests')
run('research/check.py')
