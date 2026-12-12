"""ビューワーの時刻指定再生を静止画・コマ列に記録。"""
from pathlib import Path
from PIL import Image,ImageDraw
from rig import Model
import tempfile,subprocess,sys
def run(viewer):
    m=Model('models/runtime.glb')
    out=Image.new('RGB',(1280,720))
    strip=Image.new('RGB',(1200,900))
    focus={'Thrust':[6,8,9,11,13],'Lunge':[7,11,13,16,20],'Sweep':[8,11,12,14,17],
           'Combo':[7,10,15,18,27],'JumpAttack':[13,21,27,31,34]}
    logs=[]
    with tempfile.TemporaryDirectory() as tmp:
        file=Path(tmp)/'sample.png'
        def shot(tag,clip,f,air):
            result=subprocess.run([viewer,'--lineup','models/'+tag+'.glb','--clip',str(clip),'--anim-frame',str(f),'--anim-fps','24','--preserve-scale','--cam-yaw','-52','--cam-pitch','20','--ortho','6.8' if air else '3.5','--out',str(file)],capture_output=True,check=True)
            logs.append(result.stdout.decode(errors='replace')+result.stderr.decode(errors='replace'))
            with Image.open(file) as pic:return pic.convert('RGB')
        for i,name in enumerate(list(m.clips)[4:]):
            n=name[6:]
            hit=m.clips[name]['extras']['peaks']
            f=hit[-1][0] if hit else {'JumpStart':16,'Guard':7,'Land':6}.get(n,4)
            air=n in ('JumpStart','JumpAttack','Land')
            pic=shot('runtime',4+i,f,air)
            out.paste(pic.resize((320,180)),(i%4*320,i//4*180))
            if n in focus:
                for k,frame in enumerate(focus[n]):
                    p=shot('final',4+i,frame,air)
                    strip.paste(p.crop((192,0,1152,720)).resize((240,180)),(k*240,list(focus).index(n)*180))
        compare=Image.new('RGB',(1280,480))
        for i,tag in enumerate(['same_C','final']):
            pic=shot(tag,8,9,False)
            compare.paste(pic.crop((360,120,1000,600)),(640*i,0))
        compare.save('plates/cpp_scale.png')
    Path('reviews/cpp.log').write_text(''.join(l for l in ''.join(logs).splitlines(True) if '[frame-time]' in l),encoding='utf8')
    out.save('plates/cpp_runtime.png');strip.save('plates/cpp_sequence.png')
if __name__=='__main__':run(str(Path(sys.argv[1]).resolve()))
