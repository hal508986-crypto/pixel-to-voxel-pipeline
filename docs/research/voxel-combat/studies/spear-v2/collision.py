"""剛体ごとに貪欲メッシュの矩形対から容積を復元。細い接触と深い埋まりを区別。"""
import numpy as np
from motion import Z
from rig import Model
def solids(m,with_prop=False):
    grids={}
    for draw in m.draw:
        j=int(draw[0,-1])
        if j==16 and not with_prop:continue
        R=Z(30.5 if 4<=j<=6 else -30.5 if 7<=j<=9 else 0)
        p=draw[:,:3]@R
        lo=p.min(0)
        quads=np.rint(p-lo).astype(int).reshape(-1,6,3)
        g=np.zeros(quads.max((0,1))+1,bool)
        for q in quads:
            a,b=q.min(0),q.max(0)
            assert sum(a==b)==1
            if a[1]==b[1]:
                g[a[0]:b[0],a[1],a[2]:b[2]]^=True
        g=np.cumsum(g,axis=1)%2==1
        assert not g[:,-1].any() and g.any()
        pts=(np.argwhere(g)+lo+.5)@R.T
        grids[j]=g,R,lo,pts
    return grids

def measure(grid,sk,m,step,prop_only=False):
    # 先に外接箱を検査し、容積の小さい側の中心が他側の内部に入る割合を計る
    bounds={}
    for j in grid:
        p=sk[:,j,:3,:3]@m.points[j].T+sk[:,j,:3,3,None]
        bounds[j]=p.min(2),p.max(2)
    stats=[]
    inv=np.linalg.inv(sk)
    for a in grid:
        for b in grid:
            if a>=b or m.parent[b]==a:continue
            if prop_only and (b!=16 or a in (6,9)):continue
            i,j=sorted((a,b),key=lambda k:len(grid[k][3]))
            g,R,lo,_=grid[j]
            pts=grid[i][3]
            mask=(np.minimum(bounds[i][1],bounds[j][1])-np.maximum(bounds[i][0],bounds[j][0])>0).all(1)
            idx=np.flatnonzero(mask)
            if not len(idx):continue
            peak=0
            for f in np.array_split(idx,1+len(idx)//32):
                rel=inv[f,j]@sk[f,i]
                q=np.floor((pts@rel[:,:3,:3].transpose(0,2,1)+rel[:,None,:3,3])@R-lo).astype(int)
                v=g[tuple(np.clip(q,0,np.array(g.shape)-1).transpose(2,0,1))]&((q>=0)&(q<g.shape)).all(2)
                counts=v.sum(1)
                if counts.max()>peak:
                    peak=int(counts.max());frame=float(f[counts.argmax()]/step)
            if peak:
                stats.append([round(100*peak/len(pts),2),m.names[i],m.names[j],frame,peak])
    return sorted(stats,reverse=True)

if __name__=='__main__':
    import sys
    m=Model('models/'+sys.argv[1]+'.glb')
    grid=solids(m)
    for n in list(m.clips)[4:]:
        sk=m.world(n,np.arange(round(m.duration(n)*24)+1)/24)@m.ibm
        print(n,measure(grid,sk,m,1)[:4])
