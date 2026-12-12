"""GLB を読み直してキー間も含めた技術監査を行う。"""
from rig import *
from collision import solids,measure
import sys
limbs={'R':7,'L':4,'r':13,'l':10}
def load(f):return json.loads(Path(f).read_text('utf8'))
def check_contract(m,rule,ts,T,S,profiles):
    gap,scale=profiles[rule['profile']]
    ratio=[.73,.16,.11] if rule['profile'].endswith('focus') else [0,0,1] if rule['profile']=='single' else [.38,.35,.27]
    dt=np.linalg.norm(T-m.rest,axis=2)
    dt[:,1]=0
    limits=np.zeros_like(dt)
    scales=np.zeros_like(dt)
    for f,g,part in rule['windows']:
        mask=(ts*24>=f-1e-4)&(ts*24<=g+1e-4)
        j=limbs[part]
        limits[mask,j:j+3]=np.array(ratio)*gap
        scales[mask,j+2]=scale
    return dict(offset_ok=bool((dt<=limits+1e-4).all()),
                leaf_ok=bool((S>=.99999).all() and (S<=1+scales[:,:,None]+1e-5).all() and np.ptp(S,axis=2).max()<1e-5),
                restored=bool(dt[[0,-1]].max()<1e-4 and np.max(abs(S[[0,-1]]-1))<1e-5),
                max_offset_vox=float(dt.max()),max_scale=float(S.max()))
def contacts(n,world,m,ts,feet,timeline):
    result={}
    for j in (12,15):
        f=ts*24
        if n=='Dash':
            windows=[(0,2),(15,16)] if j==12 else [(7,10)]
        elif n in ('DiveKick','AerialCombo'):
            windows=[(0,5),(next(t for t,k in timeline if k in ('impact','land')),f[-1])]
        elif n in ('HighKick','Combo','FrontKick','RoundhouseKick') and j==15:
            start=next(a[0] for a,b in zip(timeline,timeline[1:]) if b[1] in ('arc','knee','coil'))
            windows=[(0,start)]
        else:windows=[(0,f[-1])]
        for start,end in windows:
            mask=(f>=start-1e-4)&(f<=end+1e-4)
            pos=world[mask,j][:,[0,2],3].copy()
            if n=='Dash':pos[:,1]+=ts[mask]*70*1.5
            result[m.names[j]+' '+str(start)+'-'+str(round(end,3))]=dict(
                vertical=float(np.abs(feet[j][mask]).max()),
                horizontal=float(np.linalg.norm(pos-pos[0],axis=1).max()))
    return result

def audit(tag):
    m=Model('models/'+tag+'.glb')
    base=Model()
    assert m.parent==base.parent and m.g['nodes']==base.g['nodes'] and m.g['skins']==base.g['skins']
    assert np.max(abs(m.skin('Idle',0,True)-np.eye(4)))<1e-5
    assert m.b.startswith(base.b) and m.g['animations'][:4]==base.g['animations']
    assert all(np.isfinite(m.arr(i)).all() for i in range(len(m.g['accessors'])))
    rules=load('data/'+tag+'_contract.json')
    defs=load('data/'+tag+'_poses.json')
    profiles=load('profiles.json')
    r=dict(errors=[],clips={},base_prefix_equal=True,bind=True,rigid=True,finite=True,hz=384,collision_hz=96)
    grid=solids(m)
    for name in list(m.clips)[4:]:
        n=name[8:]
        for (j,k),(t,v) in m.tracks(name).items():
            assert np.all(np.diff(t)>0) and t[0]==0 and len(v)==len(t)
            if k=='rotation':assert np.max(abs(np.linalg.norm(v,axis=1)-1))<1e-5
        ts=np.arange(round(m.duration(name)*384)+1)/384
        T,Q,S=m.local(name,ts)
        W=m.world(name,ts);sk=W@m.ibm
        verify=check_contract(m,rules[n],ts,T,S,profiles)
        A=W[:,:,:3,:3]
        shear=float(np.max(abs(A.transpose(0,1,3,2)@A-np.eye(3)*S[:,:,None,:]**2)))
        feet={j:(sk[:,j,1,:3]@m.points[j].T).min(1)+sk[:,j,1,3] for j in m.points}
        floor=float(min(x.min() for x in feet.values()))
        support=contacts(n,W,m,ts,feet,defs[n]['timeline'])
        overlap=measure(grid,sk[::4],m,4)
        rotation=float(np.degrees(2*np.arccos(np.clip(abs((Q[1:]*Q[:-1]).sum(2)),0,1))).max())
        loop=float(abs(sk[-1]-sk[0]).max())
        status=dict(contract=all(verify[k] for k in ('offset_ok','leaf_ok','restored')),shear=shear<1e-5,
                    floor=floor>=-.05,return_pose=loop<.001,nonadjacent=not overlap or overlap[0][0]<10,
                    support=all(a['vertical']<=.3 and a['horizontal']<=(1.5 if n=='Dash' else .12) for a in support.values()),
                    subframe=rotation<=14)
        r['errors']+=[n+'/'+k for k,v in status.items() if not v]
        r['clips'][n]=dict(status=status,contract=verify,shear=shear,floor=floor,support=support,
            nonadjacent_percent_pair_frame_vox=overlap,peak_degrees_per_384s=rotation,return_residual=loop)
    dump('reviews/'+tag+'.json',r)
    print(tag,r['errors'],flush=True)
if __name__=='__main__':
    for tag in sys.argv[1:]:audit(tag)
