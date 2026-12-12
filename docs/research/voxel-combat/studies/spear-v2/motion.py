"""制作時の制御点から姿勢を解き、局所TRSへ戻す。"""
from prop import *
def X(a):
    c,s=cos(radians(a)),sin(radians(a))
    return np.array([[1.,0,0],[0,c,-s],[0,s,c]])
def Y(a):
    c,s=cos(radians(a)),sin(radians(a))
    return np.array([[c,0,s],[0,1.,0],[-s,0,c]])
def length(x):return sqrt(x@x)
from math import sqrt
def unit(x):return x/max(1e-9,length(x))
def align(a,b):
    a,b=unit(a),unit(b)
    x,y,z=a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]
    k=np.array([[0.,-z,y],[z,0,-x],[-y,x,0]])
    return np.eye(3)+k+k@k/max(1e-8,1+a@b)
def chain(v,pole,a,b):
    u=unit(v);d=length(v)
    h=(a*a-b*b+d*d)/(2*d)
    return h*u+sqrt(max(0,a*a-h*h))*unit(pole-u*(u@pole))
def feet(m,T,W,p,floor,loc):
    step,lift,alt,tuck=p['feet']
    if loc is not None:
        T[1]=loc[1,:3,3];W[1]=loc[1,:3,:3];W[10:16]=loc[10:16,:3,:3]
        return
    for s,h in [(1,10),(-1,13)]:
        target=np.array([12*s,8.,10*s])
        if s>0:target+=[0,lift,step]
        hip=W[1]@T[h]
        if tuck:
            target+=tuck*(np.array([2,19,12]) if s>0 else np.array([-2,12,-8]))
        floor.append((s,h,target,hip))
        r=target-hip-T[1]
        T[1,1]=min(T[1,1],target[1]-hip[1]+sqrt(max(1,25.90**2-r[0]**2-r[2]**2)))
    for s,h,target,hip in floor:
        v=target-hip-T[1]
        knee=chain(v,np.array([s*.50,0,1]),sqrt(145),14)
        W[h]=align(T[h+1],knee)
        W[h+1]=align(T[h+2],v-knee)
        W[h+2]=Y(s*15)@X(tuck*(26 if s>0 else 52))
def solve(m,p,d,profile='A',loc=None,rev=1):
    h,z,x,hip,yaw,bend,bank,look=p['body']
    az,pitch,side,rise,front,slide,roll,space=p['prop']
    step,lift,alt,tuck=p['feet']
    T=np.vstack([m.rest,[0,0,0]])
    W=np.tile(np.eye(3),(17,1,1));S=np.ones((17,3))
    T[0,1]=alt;T[1]=x,h,z
    W[1]=Y(hip)
    feet(m,T,W,p,[],loc)
    if rev>=2 and loc is not None:
        low=min(((m.points[j]+m.ibm[j,:3,3])@W[j,1]).min()+loc[j,1,3] for j in (12,15))
        if low<.7:T[1,1]+=.06-low
    W[2]=Z(bank)@X(bend)@Y(yaw)
    W[3]=X(look+bend*.23)@Y(az*.26)@Z(bank*.35)
    W[16]=Y(az)@X(-pitch)
    axis=W[16][:,2]
    center=T[1]+Y(az)@np.array([side,rise,front])
    span=d['span']+space
    bases=[]
    reach,weight,grow=PROFILES[profile]
    for s,j in [(1,4),(-1,7)]:
        sh=T[1]+W[1]@T[2]+W[2]@T[j]
        handroll=roll if s>0 or rev==1 else -6
        if rev>=3 and s<0:handroll=-122
        W[j+2]=W[16]@Z(handroll-s*30.5)
        S[j+2]+=grow*float(s>0)*np.clip(slide/15,0,1)
        offset=axis*(s*span/2)-W[j+2]@(palm(s)*S[j+2])
        bases.append((s,j,sh,offset))
    target=center.copy()
    # 2つの到達球の共通領域へ同じ剛体を投影
    for _ in range(9):
        residual=0
        for s,j,sh,offset in bases:
            v=center+offset-sh
            excess=length(v)-(26.8+reach)
            if excess>0:
                center-=unit(v)*excess;residual=max(residual,excess)
        if residual<1e-6:break
    for s,j,sh,offset in bases:
        v=center+offset-sh
        extra=min(reach,max(0,length(v)-26.8))
        delta=unit(v)*extra
        a=14.5+(1-weight)*extra
        pole=Y(az)@np.array([.68,-.95,1.5] if s>0 else [-1.1,-.95,-1.2])
        if rev>=2 and s<0:pole=Y(az)@np.array([.05,-1.8,-.9])
        if rev>=3 and s<0:pole=Y(az)@np.array([-.54,-1.8,-.9])
        elbow=chain(v-delta*weight,pole,a,12.5)
        W[j]=align(T[j+1],elbow)
        W[j+1]=align(T[j+2],v-delta*weight-elbow)
        T[j]+=W[2].T@(weight*delta)
        T[j+1]+=unit(T[j+1])*((1-weight)*extra)
    T[16]=palm(-1)+W[9].T@axis*(span/2+slide)
    Q=Rotation.from_matrix(W[np.maximum(0,m.parent+[9])].transpose(0,2,1)@W).as_quat()
    return T,Q,S,[span,slide,length(target-center)]
PROFILES={'A':(0,1,0),'B':(5,.52,0),'C':(5,.52,.22),'D':(3.2,.84,0)}
def bake(m,n,keys,rate,extras):
    T,Q,S,meta=map(np.array,zip(*keys))
    for i in range(1,len(Q)):
        Q[i,(Q[i]*Q[i-1]).sum(1)<0]*=-1
    ch={}
    for j in range(17):
        if j:ch[j,'rotation']=Q[:,j]
        if j==16 or np.max(abs(T[:,j]-m.rest[j]))>1e-6:ch[j,'translation']=T[:,j]/70
        if np.max(abs(S[:,j]-1))>1e-7:ch[j,'scale']=S[:,j]
    ts=np.arange(len(T))/rate
    extras.update(hz=rate,grips=meta.tolist())
    m.add_clip(n,ts,ch,extras)
    return dict(seconds=ts.tolist(),tracks={str(j)+'.'+k:v.astype('f').tolist() for (j,k),v in ch.items()})
def blocking():
    from poses import P
    m=Model();d=spec('standard')
    equip(m,d)
    bake(m,'Drawings',[solve(m,p,d,'D') for p in P.values()],24,dict(loop=False,poses=list(P)))
    m.save('models/blocking.glb')
    dump('data/blocking.json',P)
if __name__=='__main__':blocking()
