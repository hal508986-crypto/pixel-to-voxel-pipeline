"""実GLBを指定カメラで再生し、部位ごとの可視率を測る。"""
from render import *
from craft import islands,project
def shot(st,sk,h=64,yaw=-52,pitch=20,ids=False):
    return st.shot(sk,yaw,pitch,h,4*h,4*h,(0,108,14),ids)
def visual(st,sk,j,h=64,yaw=-52,pitch=20):
    full=np.asarray(shot(st,sk,h,yaw,pitch,True))[:,:,0]
    solo=sk.copy();solo[:,0,3]+=2000;solo[j]=sk[j]
    alone=np.asarray(shot(st,solo,h,yaw,pitch,True))[:,:,0]==j+1
    count=int(alone.sum());mask=full>0
    return mask,dict(isolated=islands(mask),area=int(mask.sum()),solo_area=count,
        occlusion=float((alone&(full!=j+1)).sum()/count) if count else None,
        head_mask=int((alone&(full==4)).sum()),clipped=bool(mask[[0,-1]].any() or mask[:,[0,-1]].any()))
def camera_args(p):
    p.add_argument('--height',type=int,default=64)
    p.add_argument('--yaw',type=float,default=-52)
    p.add_argument('--pitch',type=float,default=20)
def change(a,b):
    return 1-float((a&b).sum()/max(1,(a|b).sum()))
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('file');p.add_argument('clip');p.add_argument('joint')
    p.add_argument('frame',type=float);camera_args(p);p.add_argument('--out',default='pose.png')
    args=p.parse_args();m=Model(args.file);s=Studio(m)
    if not 0<=args.frame<=m.duration(args.clip)*24+.0001:raise ValueError('クリップの範囲外')
    sk=m.skin(args.clip,args.frame/24);cam=(args.height,args.yaw,args.pitch)
    shot(s,sk,*cam).save(args.out)
    print(json.dumps(visual(s,sk,m.names.index(args.joint),*cam)[1]))
