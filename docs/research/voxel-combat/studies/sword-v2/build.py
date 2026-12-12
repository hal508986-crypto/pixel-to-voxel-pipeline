from motion import *
from poses import P
from copy import deepcopy
profiles={'A':(0,0,0),'B':(5,.5,0),'C':(0,0,1),'D':(3.6,.81,.68)}
def arm(az,el,s):
    return Y(az)@X(-90-el)@Z(-s*30.5)
def solve(m,p,mode='D',loc=None,rev=1):
    h,z,hip,yaw,bend=p['body']
    az,e,r=p['blade']
    T=m.rest.copy();W=np.tile(np.eye(3),(17,1,1))
    T[0,1]=p['feet'][2];T[1]=0,h,z;W[1]=Y(hip)
    feet(m,T,W,p,[],loc)
    if loc is not None:
        low=min(((m.points[j]+m.ibm[j,:3,3])@W[j,1]).min()+loc[j,1,3] for j in (12,15))
        if low<.7:T[1,1]+=.05-low
    W[2]=X(bend)@Y(yaw)
    W[3]=X(.32*bend)@Y(.23*yaw)
    W[16]=Y(az)@X(-e)@Z(r)
    for s,j,k in [(1,4,'left'),(-1,7,'arm')]:
        a,b,c,d=p[k];W[j]=arm(a,b,s);W[j+1]=W[j+2]=arm(c,d,s)
    cap,ratio,follow=profiles[mode]
    power=float(p['power'])
    u=unit(W[7]@T[8]);v=unit(W[8]@T[9])
    # 用意したシルエットから先端目標を置き、手首中心を逆算して腕の方向へ反映
    a=W[16][:,2];sh=W[1]@T[2]+W[2]@T[7]
    pivot=sh+14.5*u+12.5*v+W[9]@T[16]
    target=pivot+54*a+power*(5*a+[0,0,4])
    dest=target-54*a-W[9]@T[16]-sh
    dr=unit(dest)-unit(14.5*u+12.5*v)
    for j,x in [(7,u),(8,v)]:
        W[j]=align(x,unit(x+follow*dr))@W[j]
    W[9]=W[8]
    if rev>=2:W[9]=W[16]@Z(30.5)
    if rev>=3:
        # 手のロールを刃とは分離し、腕と小道具の投影が重なる位置を避ける
        roll=np.clip((p['arm'][2]-az)*2.5,-90,90)
        W[9]=Y(az)@X(-e)@Z(30.5+roll+p.get('twist',0.))
    T[7]+=W[2].T@(unit(dest)*power*cap*ratio)
    T[8]+=unit(T[8])*power*cap*(1-ratio)
    R=W[np.maximum(0,m.parent)].transpose(0,2,1)@W
    if rev>=2 and loc is None:
        y=min(T[1,1]+sum((W[m.parent[j]]@T[j])[1] for j in (h,h+1,h+2))+((m.points[h+2]+m.ibm[h+2,:3,3])@W[h+2,1]).min() for h in (10,13))
        T[1,1]-=min(0,y)
    return T,Rotation.from_matrix(R).as_quat()
def bake(m,name,keys,rate,ex):
    t,q=map(np.array,zip(*keys))
    signs=np.where((q[1:]*q[:-1]).sum(2)<0,-1,1).cumprod(0)
    q[1:]*=signs[:,:,None]
    tracks={}
    for j in range(17):
        if j:tracks[j,'rotation']=q[:,j]
        if np.max(abs(t[:,j]-m.rest[j]))>1e-6:tracks[j,'translation']=t[:,j]/70
    ts=np.arange(len(keys))/rate
    m.add_clip(name,ts,tracks,ex)
    return dict(seconds=ts.tolist(),tracks={str(j)+'.'+k:v.astype('f').tolist() for (j,k),v in tracks.items()})
def block():
    m=Model('input/standard.glb')
    bake(m,'Drawings',[solve(m,p) for p in P.values()],24,dict(poses=list(P)))
    m.save('models/blocking.glb');dump('data/blocking.json',P)
if __name__=='__main__':block()
