from stage import *
from collision import solids,measure
def load(f):return json.loads(Path(f).read_text('utf8'))
def audit(tag):
    m=read(tag);base=Model();grid=solids(m,True)
    assert m.parent==base.parent+[9] and np.max(abs(m.skin('Idle',0,True)-np.eye(4)))<1e-5
    for l,r in zip(m.draw,base.draw):np.testing.assert_allclose(l,r,atol=1e-5)
    for n in base.clips:
        assert set(m.tracks(n))==set(base.tracks(n))
        for k,v in base.tracks(n).items():
            for a,b in zip(v,m.tracks(n)[k]):np.testing.assert_allclose(a,b,atol=1e-6)
    assert all(np.isfinite(m.arr(i)).all() for i in range(len(m.g['accessors'])))
    contracts=load('data/'+tag+'_contract.json') if tag!='v1' else {}
    reports={};errors=[];out={};hz=384
    for n,name in names.items():
        if name not in m.clips:continue
        for (j,k),(ts,vs) in m.tracks(name).items():
            assert ts[0]==0 and np.all(np.diff(ts)>0) and len(ts)==len(vs)
            if k=='rotation':assert np.max(abs(np.linalg.norm(vs,axis=1)-1))<1e-5
        N,peaks=timings(m,n)
        t=np.arange(N*16+1)/hz;f=t*24
        T,Q,S=m.local(name,t);W=m.world(name,t);sk=W@m.ibm
        R=W[:,16,:3,:3];o=W[:,16,:3,3]
        points=dict(seconds=t,grip=o,rotation=R,axis=R[:,:,2],edge=-R[:,:,1],root=W[:,0,:3,3],left=W[:,6,:3,3],wrist=W[:,9,:3,3])
        for j,k in [(18,'base'),(19,'tip')]:
            points[k]=o+R@(np.array(m.g['nodes'][j]['translation'])*70)
        for k in ['tip','base','grip','wrist','left']:
            points[k+'_velocity']=np.gradient(points[k],axis=0)*hz
        omega=np.gradient(R,axis=0)@R.transpose(0,2,1)*hz
        points['angular_velocity']=omega[:,[2,0,1],[1,2,0]]
        vel=points['tip_velocity'];speed=np.linalg.norm(vel,axis=1)
        axis=points['axis'];edge=points['edge']
        perp=vel-(axis*vel).sum(1)[:,None]*axis
        match=(perp*edge).sum(1)/np.maximum(1e-6,np.linalg.norm(perp,axis=1))
        points.update(speed=speed,edge_cos=match)
        out.update({n+'_'+k:v for k,v in points.items()})
        stats=[]
        for hit,key in peaks:
            sl=(f>hit-4)&(f<=hit)
            def delta(x):return np.linalg.norm(np.gradient(x,axis=0),axis=1)
            stats.append(dict(hit=hit,last2=float(speed[sl&(f>hit-2)].sum()/max(speed[sl].sum(),1e-5)),
                 peak_speed=float(speed[sl].max()),edge_cos=None if n=='Thrust' else float(np.average(match[sl],weights=np.linalg.norm(perp[sl],axis=1)+1e-6)),
                 order={m.names[j]:float(f[sl][delta(W[:,j,:3,:3].reshape(len(t),9))[sl].argmax()]) for j in (1,2,7,8,9,16)}))
        floor={j:(sk[:,j,1,:3]@m.points[j].T).min(1)+sk[:,j,1,3] for j in (12,15,16)}
        support={}
        for j in (12,15):
            step=0
            windows=[(0,N)]
            if n=='Walk':windows=[(3,8)] if j==12 else [(15,20)];step=.6279
            if n=='Dash':windows=[(0,2),(15,16)] if j==12 else [(7,10)];step=1.5
            if n=='Thrust' and j==12:windows=[(0,6),(11,14),(N-1,N)] if tag!='v1' else [(0,4),(10,13)]
            if n=='JumpSlash':windows=[(0,5),(26,N)]
            if n=='DashSlash':windows=[(5,N)] if j==15 or tag=='R1' else [(9,N-9)]
            for a,b in windows:
                mask=(f>=a)&(f<=b);xz=W[mask,j][:,[0,2],3].copy();xz[:,1]+=t[mask]*step*70
                support[str((j,a,b))]=[float(abs(floor[j][mask]).max()),float(np.linalg.norm(xz-xz[0],axis=1).max())]
        grip=float(np.linalg.norm(T[:,16]-m.rest[16],axis=1).max())
        shear=float(abs(R.transpose(0,2,1)@R-np.eye(3)).max())
        rule=contracts.get(n,dict(windows=[],cap=[0,0,0]))
        limits=np.zeros((len(t),17))
        cap,w,_=rule['cap']
        for a,b in rule['windows']:
            active=(f>=a)&(f<=b);limits[active,7]=cap*w;limits[active,8]=cap*(1-w)
        dist=np.linalg.norm(T-m.rest,axis=2);dist[:,:2]=0
        body=measure(grid,sk[::4],m,4)
        prop=[a for a in body if 'Weapon_R' in a[1:3] and 'Hand_R' not in a[1:3]]
        body=[a for a in body if 'Weapon_R' not in a[1:3]]
        floor_min=float(min(x.min() for x in floor.values()))
        gates=dict(grip=grip<.0001,rigid=shear<.00001 and np.max(abs(S-1))<1e-6,
            contract=np.max(dist-limits)<.0001,restored=dist[-1].max()<.0001,
            floor=floor_min>=-.06,support=all(a<.32 and b<.55 for a,b in support.values()),
            body=not body or body[0][0]<10,prop=not prop or prop[0][0]<8)
        reports[n]=dict(grip=grip,shear=shear,tipZ=float(points['tip'][:,2].max()),floor=floor_min,prop_min=float(floor[16].min()),
            offset=float(dist.max()),support=support,body=body,prop=prop,stats=stats,gates={k:bool(v) for k,v in gates.items()})
        bad=[k for k,v in gates.items() if not v]
        errors.extend(n+'/'+k for k in bad)
        if bad or stats:print(tag,n,','.join(bad),round(floor_min,2),body[:1],prop[:1],[round(x['edge_cos'] or 0,2) for x in stats],flush=True)
    dump('reviews/'+tag+'.json',dict(errors=errors,clips=reports,hz=hz,collision_hz=96,base=True,bind=True,weights=True))
    np.savez_compressed('data/'+tag+'_telemetry.npz',**out)
if __name__=='__main__':
    for tag in sys.argv[1:]:audit(tag)
