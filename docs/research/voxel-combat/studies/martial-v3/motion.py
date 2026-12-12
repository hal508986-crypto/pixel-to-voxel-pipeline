"""制作時の世界姿勢指定と脚の解析 IK。出力はローカル TRS。"""
from rig import *
from poses import P,C
from math import sin,cos,radians,sqrt
from copy import deepcopy

def X(a):
    s,c=sin(radians(a)),cos(radians(a))
    return np.array([[1.,0,0],[0,c,-s],[0,s,c]])
def Y(a):
    s,c=sin(radians(a)),cos(radians(a))
    return np.array([[c,0,s],[0,1.,0],[-s,0,c]])
def Z(a):
    s,c=sin(radians(a)),cos(radians(a))
    return np.array([[c,-s,0],[s,c,0],[0,0,1.]])
def unit(v):
    return v/np.linalg.norm(v)
def align(a,b):
    a,b=unit(a),unit(b)
    x,y,z=np.cross(a,b)
    K=np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
    return np.eye(3)+K+K@K/(1+a@b)
def blend(a,b,t):
    if t==0:return a
    if t==1:return b
    return Rotation.from_rotvec(Rotation.from_matrix(b@a.T).as_rotvec()*t).as_matrix()@a

def ik(hip,target,s,rest):
    v=target-hip
    d=np.linalg.norm(v)
    a,b=map(np.linalg.norm,rest)
    u=unit(v)
    pole=np.array([.41*s,0,1.])
    h=(a*a-b*b+d*d)/(2*d)
    knee=h*u+sqrt(max(0,a*a-h*h))*unit(pole-u*(pole@u))
    return align(rest[0],knee),align(rest[1],v-knee)

# 分散移動の総和と末端の等方拡大率。親へのスケールは与えない。
PROFILES={'strict_focus':(2.4,0),'strict_drive':(3.6,0),'strict_mixed':(5,0),
          'focus':(2.4,.36),'drive':(3.6,.22),'fixed':(0,0),'split':(8,0),'scale':(0,.48),'mixed':(5,.25),
          'subtle':(2,.09),'extreme':(18,.72),'single':(10,0)}

def solve(m,p,ex,profile,dash=None,revision=1):
    T=m.rest.copy()
    S=np.ones((16,3))
    W=np.tile(np.eye(3),(16,1,1))
    y,z,x,yaw,lean,bank,hip,gaze=p['body']
    T[1]=x,y,z
    W[1]=Y(hip)
    W[2]=Z(bank)@X(lean)@Y(yaw)
    W[3]=Z(bank*.27)@X(gaze+lean*.32)@Y(yaw*.24)
    if revision>=2:
        for s,h,key in ((1,10,'l'),(-1,13,'r')):
            if p[key][-1]==0:
                origin=T[1]+W[1]@T[h]
                d2=sum((origin[[0,2]]-[13*s,10*s])**2)
                T[1,1]=min(T[1,1],14+sqrt(max(1,26**2-d2)))
    for s,u,h,k in ((1,4,10,'L'),(-1,7,13,'R')):
        a,b,c,d,e=p[k]
        W[u]=X(-a)@Z(s*(c-30.5))
        W[u+1]=X(-b)@Z(s*(d-30.5))
        W[u+2]=X(-b-e)@Z(s*(d-30.5))
        a,b,c,d,e,w=p[k.lower()]
        origin=T[1]+W[1]@T[h]
        target=np.array([13*s,8,10*s])
        A,B=ik(origin,target,s,T[h+1:h+3])
        W[h]=blend(A,Y(d)@X(-a)@Z(s*e),w)
        W[h+1]=blend(B,Y(d)@X(-b)@Z(s*e),w)
        W[h+2]=blend(Y(12*s),Y(d)@X(c),w)
        if revision>=4 and 0<w<1:
            # 膝を曲げる量を二分探索し、足首のロールを保ったまま床をクリア
            top=W[h]@T[h+1]
            bottom=W[h+1]@T[h+2]
            sole=((m.points[h+2]+m.ibm[h+2,:3,3])@W[h+2,1]).min()
            clearance=18*w*(1-w)
            def height(delta):
                return origin[1]+(X(-delta)@top+X(delta)@bottom)[1]+sole
            if height(0)<clearance:
                lower,upper=0.,72.
                for _ in range(16):
                    mid=(lower+upper)/2
                    if height(mid)<clearance:lower=mid
                    else:upper=mid
                W[h]=X(-upper)@W[h]
                W[h+1]=X(upper)@W[h+1]
        if revision==2 and 0<w<1:
            # 収脚途中の足裏だけを浮かせ、支持脚を残す
            origin=T[1]+W[1]@T[h]
            foot=origin+W[h]@T[h+1]+W[h+1]@T[h+2]
            low=((m.points[h+2]+m.ibm[h+2,:3,3])@W[h+2,1]).min()
            if foot[1]+low<4*w*(1-w)*5:
                foot[1]=4*w*(1-w)*5-low
                W[h],W[h+1]=ik(origin,foot,s,T[h+1:h+3])
        for name,j in ((k,u),(k.lower(),h)):
            gap,scale=PROFILES[profile]
            if not ex[name]:continue
            S[j+2]+=scale*ex[name]
            weights=[.73,.16,.11] if profile.endswith('focus') else [.38,.35,.27]
            for i,weight in enumerate([0,0,1] if profile=='single' else weights):
                direction=W[j+min(i,1)]@unit(T[j+min(i+1,2)])
                T[j+i]+=W[m.parent[j+i]].T@direction*(gap*weight*ex[name])
    if dash is not None:
        T[1]=dash[1,:3,3]
        W[1]=dash[1,:3,:3]
        W[10:]=dash[10:,:3,:3]
    Q=Rotation.from_matrix(W[np.maximum(0,m.parent)].transpose(0,2,1)@W).as_quat()
    # 地面に近い遊脚が回収中に床へ刺さらないように全体を補正
    pos=np.zeros_like(T)
    for j in range(1,16):
        parent=m.parent[j]
        pos[j]=pos[parent]+W[parent]@T[j]
    lo=min(((m.points[j]+m.ibm[j,:3,3])*S[j]@W[j,1]).min()+pos[j,1] for j in (10,11,12,13,14,15))
    if dash is not None and revision>=5:
        T[1,1]+=.06-lo
    else:
        T[1,1]+=max(0,-lo)
    return T,Q,S

def interpolate(a,b,t):
    p={k:np.array(a[k])*(1-t)+np.array(b[k])*t for k in ('body','L','R','l','r')}
    ex={k:float((a['hit']==k)*(1-t)+(b['hit']==k)*t) for k in 'LRlr'}
    return p,ex

def describe(tag,name):
    if tag=='runtime':
        p,c,profile,ease=describe('final',name)
        return p,c,'strict_'+profile,ease
    p,c=deepcopy(P),deepcopy(C[name])
    profile=tag if tag in PROFILES else 'fixed'
    if tag=='R2':
        from revisions import second
        return second(p,c,name)
    if tag=='R3':
        from revisions import third
        return third(p,c,name)
    if tag in ('R4','final','fixed','step','smooth') or tag.startswith('tuned_'):
        from revisions import fourth
        p,c,profile,ease=fourth(p,c,name)
        if tag in ('fixed','final','smooth','step') or tag.startswith('tuned_'):
            if name=='Dash':c=[[0,'runB'],[7,'runA'],[15,'runB'],[16,'runB']]
            p['recoil']['L']=[44,125,49,0,0]
            p['turn']['L']=[47,126,48,0,0]
            if name=='RoundhouseKick':
                p['sweep']['r']=[94,58,-18,43,7,1]
            if name=='PalmStrike':
                p['palm']['L']=[83,93,5,0,77]
        if tag=='fixed':
            profile='fixed'
            p['high']['r']=[132,140,-53,13,5,1]
        if tag in ('step','smooth'):ease=tag+'4'
        if tag.startswith('tuned_'):
            profile=tag[6:]
            if profile=='fixed':
                p['cross']['body'][4]=29
                p['high']['r']=[129,137,-50,16,5,1]
            if profile=='scale':
                p['cross']['R']=[89,92,1,-4,0]
                p['high']['r']=[131,142,-59,11,6,1]
            if profile=='split':
                p['cross']['body'][3]=37
                p['high']['r']=[135,139,-54,12,0,1]
        return p,c,profile,ease
    return p,c,profile,'smooth'

def build(tag,block=False):
    m=Model()
    records={}; defs={}; contracts={}; roots={}
    for name in C:
        poses,c,profile,ease=describe(tag,name)
        if block:
            c=[[i,k] for i,k in enumerate(dict.fromkeys(k for _,k in c))]
        defs[name]=dict(timeline=c,poses={k:poses[k] for _,k in c},profile=profile,ease=ease)
        rev={'snap':2,'accent':3,'polish':4,'step4':4,'smooth4':4}.get(ease,1)
        if name=='Dash' and rev==4 and tag!='R4':rev=5
        sub=8 if rev>=4 and name not in ('Idle','Guard') and (name!='Dash' or rev==5) else 4
        frames=np.arange(0,c[-1][0]*sub+1)/sub if not block else np.arange(len(c))
        times=frames/24
        dash=m.world('Dash',times) if name=='Dash' else [None]*len(times)
        result=[]; windows=[]; peaks=[]
        for (t0,k0),(t1,k1) in zip(c,c[1:]):
            a,b=poses[k0],poses[k1]
            if b['hit'] and k0!=k1:peaks.append([t1,k1,b['hit']])
            for key in sorted(set((a['hit'],b['hit']))-{''}):
                windows.append([t0,t1,key])
        for f,D in zip(frames,dash):
            i=min(len(c)-2,max(j for j,(t,k) in enumerate(c) if t<=f))
            t0,k0=c[i];t1,k1=c[i+1]
            a,b=poses[k0],poses[k1]
            u=(f-t0)/(t1-t0)
            v=u*u*(3-2*u)
            if ease=='snap' and b['hit'] and not a['hit']:v=u**2.5
            if ease=='step4': v=np.floor(u*3)/3
            if ease in ('accent','polish') and b['hit'] and not a['hit']:v=u**3*(4-3*u)
            p,ex=interpolate(a,b,v)
            if rev>=3:
                for leg in 'lr':
                    if a[leg][-1]!=b[leg][-1]:
                        p[leg][:5]=(a if a[leg][-1] else b)[leg][:5]
            result.append(solve(m,p,ex,profile,D,rev))
        T,Q,S=map(np.array,zip(*result))
        for i in range(1,len(Q)):
            Q[i,(Q[i]*Q[i-1]).sum(1)<0]*=-1
        channels={}
        for j in range(1,16):
            channels[j,'rotation']=Q[:,j]
            if np.max(abs(T[:,j]-m.rest[j]))>1e-7:channels[j,'translation']=T[:,j]/70
            if np.max(abs(S[:,j]-1))>1e-7:channels[j,'scale']=S[:,j]
        extras=dict(loop=name in ['Idle','Dash'],peaks=peaks,profile=profile)
        m.add_clip('Martial_'+name,times,channels,extras)
        records[name]=dict(seconds=times.tolist(),tracks={m.names[j]+'.'+k:v.astype('f').tolist() for (j,k),v in channels.items()})
        contracts[name]=dict(windows=windows,profile=profile)
        roots[name]=dict(root='in-place',axis='+Z',pelvis_vox=T[:,1].round(5).tolist(),fps=24*sub,external_mps=1.5 if name=='Dash' else 0)
    m.save('models/'+tag+'.glb')
    dump('data/'+tag+'_poses.json',defs)
    if not block:
        dump('data/'+tag+'.json',records)
        dump('data/'+tag+'_contract.json',contracts)
        dump('data/'+tag+'_root.json',roots)
        dump('profiles.json',PROFILES)

if __name__=='__main__':
    import sys
    for tag in sys.argv[1:]:build(tag,tag=='blocking')
