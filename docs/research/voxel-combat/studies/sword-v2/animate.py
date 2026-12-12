from build import *
from poses import p as pose
import sys
sheets={
'Idle':'0ready 16breath 42ready','Walk':'0ready 6breath 12ready 18breath 24ready',
'Dash':'0run 4pass 8run 12pass 16run',
'Slash_01':'0ready 6coil 8coil 11cut 14end 17end 21pull 26ready',
'Slash_02':'0ready 6low 9rise 12sky 15sky 24ready',
'Slash_03':'0ready 7open 11arc 14wide 17wide 21curl 27ready',
'Combo':'0ready 5coil 8cut 11end 15low 18rise 21sky 25open 29arc 32wide 36wide 40curl 46ready',
'Thrust':'0ready 6load 8step 11drive 14drive 18back 23ready',
'Guard':'0ready 5cover 11cover 14block 18cover 23cover 29ready',
'Heavy':'0ready 10tower 16tower 21hammer 24earth 29earth 34pull 42ready',
'JumpSlash':'0ready 5fold 13air 16air 21dive 26land 29land 38ready',
'DashSlash':'0run 5open 9arc 12wide 15wide 19curl 24ready'}
names={n:('Sword_' if i<9 else 'Swordsman_')+n for i,n in enumerate(sheets)}
hits=['cut','rise','arc','drive','hammer','dive']
def parse(s):
    import re
    return [(int(f),k) for f,k in re.findall(r'(\d+)([a-z]+)',s)]
def recipe(tag,n):
    from rounds import refine
    p={k:{a:np.array(v,float) for a,v in row.items()} for k,row in P.items()}
    s=sheets[n]
    mode={'R1':'A','R2':'B','R3':'C','fixed':'A'}.get(tag,'D')
    if tag.startswith(('same_','fit_')):mode=tag[-1]
    return refine(tag,n,p,s,mode)
def ease(a,b,u,rev,key):
    smooth=lambda x:x*x*(3-2*x)
    if rev==1:return smooth(u)
    if b in hits and a!=b:
        if b=='drive':return u**4*(5-4*u)
        if rev==2:return u**3*(4-3*u)
        if key=='body':return smooth(u)
        if key=='blade':
            if rev>=5 and b in ('cut','hammer','dive'):return u*u*(1.84-.84*u)
            if rev>=4 and b in ('cut','hammer','dive'):return u*u*(1.64-.64*u)
            return u*u*(1.16-.16*u)
        return u*u*(1.8-.8*u)
    if a in hits and b!=a and rev>=3:return u+u*u*(1-u)
    return smooth(u)
def make(tag):
    rev=int(tag[-1]) if tag[0]=='R' else 5
    size=tag.split('_')[-1] if tag.endswith(('short','long')) else 'standard'
    m=Model('input/'+size+'.glb')
    defs={};dense={};root={};events={};contracts={}
    for n,name in names.items():
        ps,s,mode=recipe(tag,n)
        seq=parse(s);rate=96 if n in ('Idle','Walk','Dash','Guard') else (384 if rev>=4 else 192)
        frames=np.arange(seq[-1][0]*rate//24+1)*24/rate
        loc=m.world(n,frames/24) if n in ('Walk','Dash') else [None]*len(frames)
        if n=='DashSlash':
            first=m.world('Dash',[0])[0]
            loc[0]=first
        keys=[];j=0
        for frame,l in zip(frames,loc):
            if frame>seq[j+1][0]:j+=1
            f,a=seq[j];g,b=seq[j+1];u=(frame-f)/(g-f)
            params={k:v+(ps[b][k]-v)*ease(a,b,u,rev,k) for k,v in ps[a].items()}
            T,Q=solve(m,params,mode,l,rev)
            if n=='DashSlash' and 0<frame<5:
                v=frame/5;v=v*v*(3-2*v)
                T[1]=keys[0][0][1]*(1-v)+T[1]*v
                idx=[1,10,11,12,13,14,15]
                qa=keys[0][1][idx];qb=Q[idx]
                Q[idx]=qa*(1-v)+qb*v*np.sign((qa*qb).sum(1))[:,None]
                Q[idx]/=np.linalg.norm(Q[idx],axis=1)[:,None]
                if rev>=2:
                    R=Rotation.from_quat(Q).as_matrix()
                    y=100
                    for h in (10,13):
                        pos=T[1].copy();A=R[1]
                        for j2 in (h,h+1,h+2):
                            pos+=A@T[j2];A=A@R[j2]
                        y=min(y,pos[1]+((m.points[h+2]+m.ibm[h+2,:3,3])@A[1]).min())
                    T[1,1]+=.05-y
            keys.append((T,Q))
        peaks=[(f,k) for i,(f,k) in enumerate(seq) if k in hits and seq[i-1][1]!=k]
        ex=dict(peaks=peaks,loop=n in ['Idle','Walk','Dash'],hz=rate,profile=mode)
        dense[n]=bake(m,name,keys,rate,ex)
        root[n]=dict(hz=rate,root_vox=[t[0].tolist() for t,q in keys],external_mps={'Dash':1.5,'Walk':.6279}.get(n,0))
        events[n]=dict(timeline=seq,**ex)
        defs[n]=dict(revision=rev,poses={k:{field:v.tolist() for field,v in ps[k].items()} for f,k in seq},timeline=seq)
        contracts[n]=dict(mode=mode,cap=profiles[mode],windows=[[f,g] for (f,a),(g,b) in zip(seq,seq[1:]) if max(ps[a]['power'],ps[b]['power'])>0])
    m.save('models/'+tag+'.glb')
    for suffix,x in [('',dense),('_poses',defs),('_events',events),('_root',root),('_contract',contracts)]:dump('data/'+tag+suffix+'.json',x)
    print(tag,flush=True)
if __name__=='__main__':
    for tag in sys.argv[1:]:make(tag)
