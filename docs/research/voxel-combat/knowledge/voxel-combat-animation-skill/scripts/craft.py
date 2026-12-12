"""24fps原画と剛体アニメーション用の小さな部品。時間単位は秒、位置はvox。"""
import numpy as np
from scipy.ndimage import label
from math import radians,sin,cos
CURVES=dict(smooth=[0,0,3,-2],snap=[0,0,0,4,-3],burst=[0,0,0,0,5,-4],
    limb=[0,0,1.8,-.8],cross=[0,0,1.84,-.84],late=[0,0,1.16,-.16],exit=[0,1,1,-1],
    arc=[0,0,2,-1],fall=[0,0,1.55,-.55],land=[0,.82,.18],spring=[0,0,1],
    early=[0,0,1.64,-.64],climb=None,power=None,step=None)
def ease(name,u,order=0):
    u=np.asarray(u,dtype=float)
    if order not in (0,1,2) or not np.isfinite(u).all() or np.any((u<0)|(u>1)):raise ValueError('進捗または微分次数')
    c=CURVES[name]
    if c is not None:return np.polynomial.polynomial.polyval(u,np.polynomial.polynomial.polyder(c,order))
    if name=='step':
        if not order:return np.floor(u*3)/3
        return np.where((u>0)&(u*3==np.floor(u*3)),np.nan,0.)
    if name=='power':return [1,2.5,3.75][order]*u**(2.5-order)
    with np.errstate(divide='ignore'):
        return 1-(1-u)**1.45 if not order else [0,1.45,-.6525][order]*(1-u)**(1.45-order)
def bake(keys,curves,hz=192):
    f,a=zip(*keys);a=np.asarray(a,float);f=np.asarray(f,float)
    if len(f)<2 or f[0]!=0 or not np.all(np.diff(f)>0) or len(curves)!=len(f)-1 or hz%24 or hz<=0 or not np.isfinite(a).all() or np.any(f!=np.floor(f)):raise ValueError('時刻・曲線数・値を確認')
    t=np.arange(round(f[-1]*hz/24)+1)/hz
    out=np.empty((len(t),*a.shape[1:]))
    for i,c in enumerate(curves):
        x,y=round(f[i]*hz/24),round(f[i+1]*hz/24)
        u=ease(c,np.linspace(0,1,y-x+1)).reshape((-1,)+(1,)*(a.ndim-1))
        out[x:y+1]=a[i]+(a[i+1]-a[i])*u
    return t,out
def distribute(direction,total,weights):
    w=np.asarray(weights,float);d=np.asarray(direction,float)
    if not np.isclose(w.sum(),1) or np.any(w<0) or np.linalg.norm(d)==0 or total<0:raise ValueError('配分または向き')
    return total*w[:,None]*d/np.linalg.norm(d)
def project(x,yaw=-52,pitch=20,height=64):
    a,b=map(radians,(yaw,pitch))
    return np.asarray(x)@np.array([[cos(a),0,-sin(a)],[-sin(b)*sin(a),cos(b),-sin(b)*cos(a)]]).T*height/112
def islands(mask):
    ids,n=label(mask,np.ones((3,3)))
    return int(np.count_nonzero(mask)-np.bincount(ids.ravel())[1:].max()) if n else 0
def split_root(root,point):return np.asarray(point)-root
def support(points,seconds,mps=0):
    a=np.array(points,float);a[:,2]+=np.asarray(seconds)*70*mps
    return float(np.linalg.norm((a-a[0])[:,[0,2]],axis=1).max())
def kinetics(path,hz,hit=None):
    v=np.gradient(path,axis=0)*hz
    s=np.linalg.norm(v,axis=1);acc=np.linalg.norm(np.gradient(v,axis=0)*hz,axis=1)
    ratio=None
    if hit is not None and hit>=4:
        f=np.arange(len(path))*24/hz
        d=s[(f>hit-4)&(f<=hit)].sum()
        if d>1e-7:ratio=float(s[(f>hit-2)&(f<=hit)].sum()/d)
    return dict(last2=ratio,max_speed=float(s.max()),max_accel=float(acc.max()),length=float(np.linalg.norm(np.diff(path,axis=0),axis=1).sum()))
def check_motion(m,name,times):
    for (j,k),(x,y) in m.tracks(name).items():
        if len(x)<2 or not np.isfinite(x).all() or not np.all(np.diff(x)>0) or not np.isfinite(y).all():raise ValueError((j,k))
        if k=='rotation' and np.max(abs(np.linalg.norm(y,axis=1)-1))>1e-4:raise ValueError('非単位回転')
    T,Q,S=m.local(name,times);W=m.world(name,times)
    A=W[:,:,:3,:3];D=A.transpose(0,1,3,2)@A
    distance=np.linalg.norm(T-m.rest,axis=2)[:,2:16]
    return dict(max_offset=float(distance.max()),end_offset=float(distance[-1].max()),scale=float(S.max()),
      shear=float(np.abs(D-np.eye(3)*np.diagonal(D,axis1=2,axis2=3)[:,:,None,:]).max()),
      bind=float(abs(m.skin(name,0,True)-np.eye(4)).max()))
