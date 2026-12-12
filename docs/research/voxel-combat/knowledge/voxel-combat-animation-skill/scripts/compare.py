"""同一画角・同一時刻で二つのGLBの連続コマを比較する。"""
from inspect_pose import *
import argparse
def strip(a,b,clip,frames,out,h=64,yaw=-52,pitch=20):
    ms=[Model(src) for src in (a,b)];ctx=gl.create_standalone_context()
    shots=[];boxes=[]
    for i,m in enumerate(ms):
        if clip not in m.clips:raise KeyError(clip)
        st=Studio(m,ctx)
        for j,f in enumerate(frames):
            if not 0<=f<=m.duration(clip)*24+.0001:raise ValueError(f)
            pic=shot(st,m.skin(clip,f/24),h,yaw,pitch)
            box=pic.getbbox()
            if not box or min(box[:2])==0 or max(box[2:])==4*h:raise ValueError('画角外または端に接触')
            shots.append((i,j,f,pic));boxes.append(box)
    # 両版の全コマで同じ矩形を使い、移動とサイズ差を残す。
    x,y=np.min(boxes,axis=0)[:2]-10;r,b=np.max(boxes,axis=0)[2:]+10
    w=max(84,int(r-x));H=int(b-y)+32
    result=Image.new('RGB',(w*len(frames),H*2),BG)
    for i,j,f,pic in shots:
        pic=pic.crop((x,y,r,b));xy=(w*j,H*i+30)
        result.paste(pic,xy,pic);label(result,xy[0]+10,xy[1]-25,'AB'[i]+'  '+str(f)+'f',14)
    result.save(out)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ('a','b','clip','out'):p.add_argument(k)
    p.add_argument('frames',type=int,nargs='+')
    camera_args(p)
    t=p.parse_args();strip(t.a,t.b,t.clip,t.frames,t.out,t.height,t.yaw,t.pitch)
