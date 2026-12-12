"""出力GLBを読み直し、密キーと中間時刻の誤差を追う。"""
from motion import *
from collision import solids,measure
import sys
def load(f):return json.loads(Path(f).read_text('utf8'))
def peak(a):return float(np.max(a))
def monitor(m,name,rule,defs,grid,hz=768):
    n=name[6:]
    ex=m.clips[name]['extras']
    N=round(m.duration(name)*hz)
    t=np.arange(N+1)/hz;frames=t*24
    T,Q,S=m.local(name,t);W=m.world(name,t);sk=W@m.ibm
    d=m.g['extras']['spear'];R=W[:,16,:3,:3];o=W[:,16,:3,3];axis=R[:,:,2]
    span,slide,correction=np.array([np.interp(t,np.arange(len(ex['grips']))/ex['hz'],a) for a in np.array(ex['grips']).T])
    data=dict(seconds=t,tip=o+axis*d['tip'],butt=o+axis*d['tail'],center=o,axis=axis,root=W[:,0,:3,3],interval=span,slide=slide)
    errors=[];angle=[]
    for side,s,j in [('L',1,6),('R',-1,9)]:
        hand=W[:,j,:3,3]+W[:,j,:3,:3]@palm(s)
        target=o+axis*(s*span/2-slide)[:,None]
        data['grip_'+side]=target;data['palm_'+side]=hand
        errors.append(np.linalg.norm(target-hand,axis=1))
        u=W[:,j,:3,2]
        angle.append(np.degrees(np.arccos(np.clip((axis*u).sum(1)/np.linalg.norm(u,axis=1),-1,1))))
    gap=peak(errors);orient=peak(angle)
    feet={j:(sk[:,j,1,:3]@m.points[j].T).min(1)+sk[:,j,1,3] for j in [12,15,16]}
    floor=min(float(x.min()) for x in feet.values())
    limits=np.zeros((len(t),17));scales=np.ones_like(limits)
    a,w,grow=rule['range_vox']
    flag=np.zeros(len(t),bool)
    for f,b in rule['intervals']:flag|=(frames>=f)&(frames<=b)
    limits[flag,4]=limits[flag,7]=a*w
    limits[flag,5]=limits[flag,8]=a*(1-w)
    scales[flag,6]+=grow
    dist=np.linalg.norm(T-m.rest,axis=2);dist[:,[0,1,16]]=0
    active=abs(dist)>1e-4
    violation=peak(dist-limits)
    contract=violation<1e-4 and peak(S-scales[:,:,None])<1e-5 and S.min()>.99999 and np.ptp(S,axis=2).max()<1e-6
    A=W[:,:,:3,:3]
    shear=peak(abs(A.transpose(0,1,3,2)@A-np.eye(3)*S[:,:,None,:]**2))
    restore=peak(dist[-1])<1e-4 and peak(abs(S[-1]-1))<1e-5
    plan=defs['timeline']
    if n=='JumpStart':restore=True
    support={}
    for j in (12,15):
        z=0
        if n=='Walk':windows=[(3,8)] if j==12 else [(15,20)];z=.6279
        elif n=='Dash':windows=[(0,2),(15,16)] if j==12 else [(7,10)];z=1.5
        elif n in ('JumpStart','Land','JumpAttack'):
            windows=[]
            if n!='Land':windows.append((0,next(f for f,k in plan if k=='fold')))
            if n!='JumpStart':windows.append((next(f for f,k in plan if k=='catch'),plan[-1][0]))
        elif j==12 and n in ('Combo','Lunge'):
            windows=[(0,next(plan[i-1][0] for i,(f,k) in enumerate(plan) if k=='stride'))]
            hit=next(f for f,k in plan if k=='line')
            windows.append((hit,max(f for f,k in plan if k in ('line','brake'))))
        else:windows=[(0,plan[-1][0])]
        for start,end in windows:
            mask=(frames>=start)&(frames<=end)
            pos=W[mask,j][:,[0,2],3].copy()
            pos[:,1]+=t[mask]*z*70
            support[m.names[j]+str([start,end])]=[peak(abs(feet[j][mask])),peak(np.linalg.norm(pos-pos[0],axis=1))]
    every=hz//96
    collisions=measure(grid,sk[::every],m,4)
    # 槍の中心線を1 vox間隔で走査。手を除外し、頭・胴・脚への侵入を記録
    probe=np.arange(d['tail'],d['tip']+1)
    xyz=o[::every,None,:]+axis[::every,None,:]*probe[None,:,None]
    inside={}
    for j in (1,2,3,4,5,7,8,10,11,12,13,14,15):
        mat=np.linalg.inv(sk[::every,j])
        occ,basis,origin,_=grid[j]
        q=np.floor((xyz@mat[:,:3,:3].transpose(0,2,1)+mat[:,None,:3,3])@basis-origin).astype(int)
        mask=((q>=0)&(q<occ.shape)).all(2)
        mask[mask]=occ[tuple(q[mask].T)]
        counts=mask.sum(1)
        if counts.max():inside[m.names[j]]=[int(counts.max()),float(counts.argmax()/4)]
    angleStep=peak(np.degrees(2*np.arccos(np.clip(abs((Q[1:]*Q[:-1]).sum(2)),0,1))))
    height=peak([v[0] for v in support.values()]);slip=peak([v[1] for v in support.values()])
    gates=dict(hold=gap<=.12 and orient<=.4,contract=bool(contract),restored=bool(restore),shear=shear<1e-5,
        floor=floor>=-.06,contact=height<.32 and slip<.55,body=not collisions or collisions[0][0]<10,
        shaft=not any(k for k in inside if 'Arm' not in k and 'Forearm' not in k),subframe=angleStep<15)
    r=dict(gates=gates,grip_vox=gap,angle_deg=orient,min_y=floor,prop_min_y=float(feet[16].min()),tip_min_y=float(data['tip'][:,1].min()),butt_min_y=float(data['butt'][:,1].min()),shoulder=peak(dist),violation=violation,scale=peak(S),shear=shear,support=support,contacts=collisions,axis_inside=inside,step=angleStep,max_projection=peak(correction))
    return r,data
def audit(tag):
    m=Model('models/'+tag+'.glb');base=Model()
    assert m.g['nodes'][:9]==base.g['nodes'][:9] and m.g['nodes'][10:16]==base.g['nodes'][10:16]
    assert m.g['animations'][:4]==base.g['animations'] and m.b.startswith(base.b)
    assert m.parent==base.parent+[9] and m.g['skins'][0]['joints']==list(range(17))
    assert np.max(abs(m.skin('Idle',0,True)-np.eye(4)))<1e-5
    assert all(np.isfinite(m.arr(i)).all() for i in range(len(m.g['accessors'])))
    grid=solids(m);defs=load('data/'+tag+'_poses.json');rules=load('data/'+tag+'_contract.json')
    r=dict(errors=[],clips={},rigid=True,finite=True,bind=True,common=True,hz=768,collision_hz=96)
    out={}
    for name in list(m.clips)[4:]:
        for (j,k),(t,v) in m.tracks(name).items():
            assert np.all(np.diff(t)>0) and t[0]==0 and len(v)==len(t)
            if k=='rotation':assert peak(abs(np.linalg.norm(v,axis=1)-1))<1e-5
        n=name[6:]
        c,track=monitor(m,name,rules[n],defs[n],grid)
        out.update({n+'_'+k:x for k,x in track.items()})
        r['clips'][n]=c
        r['errors'].extend(n+'/'+k for k,passed in c['gates'].items() if not passed)
    dump('reviews/'+tag+'.json',r)
    np.savez_compressed('data/'+tag+'_telemetry.npz',**out)
    print(tag,r['errors'],flush=True)
def summary(tag):
    r=load('reviews/'+tag+'.json')
    for n,v in r['clips'].items():
        print(n, [k for k,a in v['gates'].items() if not a],np.round([v[k] for k in ('grip_vox','angle_deg','min_y','prop_min_y','shoulder','step')],3),v['contacts'][:1],v['axis_inside'])
if __name__=='__main__':
    for tag in sys.argv[1:]:audit(tag)
