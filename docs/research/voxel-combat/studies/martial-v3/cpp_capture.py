"""任意のリポジトリ側 quarter_viewer.exe で実機照合。"""
import subprocess,sys
from pathlib import Path
from PIL import Image
from rig import Model
def capture(viewer,tag):
    m=Model('models/'+tag+'.glb')
    montage=Image.new('RGB',(1280,720))
    prefix='plates/cpp_' if tag=='final' else 'plates/runtime_'
    for i,n in enumerate(list(m.clips)[4:]):
        peaks=m.clips[n]['extras']['peaks']
        frame=peaks[-1][0] if peaks else 2 if i==1 else 5
        out=prefix+n[8:]+'.png'
        subprocess.run([str(viewer),'--lineup','models/'+tag+'.glb','--clip',str(i+4),'--anim-frame',str(frame),'--anim-fps','24','--preserve-scale','--cam-yaw','-55','--out',out],check=True)
        im=Image.open(out).crop((160,0,1120,720)).resize((320,240))
        montage.paste(im,(i%4*320,i//4*240))
    montage.save('plates/cpp_'+tag+'.png')
if __name__=='__main__':
    viewer=Path(sys.argv[1]).resolve()
    for tag in ['runtime','final']:capture(viewer,tag)
    subprocess.run([str(viewer),'--lineup','models/fixed.glb,models/tuned_split.glb,models/tuned_scale.glb,models/final.glb','--clip','7','--anim-frame','11','--anim-fps','24','--preserve-scale','--cam-yaw','-70','--out','plates/cpp_scale_check.png'],check=True)
