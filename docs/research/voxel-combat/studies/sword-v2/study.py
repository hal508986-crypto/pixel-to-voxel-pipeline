"""実GLBの表示差と移動量を集計。24fpsの打点時刻に対し、区間内は384Hzで測る。"""
from audit import *
from generate import TAGS
from build import profiles
def main():
    result={}
    ref=read('final')
    dump('data/skeleton.json',dict(names=ref.names,parent=ref.parent,nodes_m=ref.g['nodes'][:20],bind_world_vox=ref.world('Idle',[0],True)[0].tolist(),inverse_bind_vox=ref.ibm.tolist(),vox_per_meter=70))
    dump('profiles.json',dict(fields=['max_vox','shoulder_fraction','target_weight'],profiles=profiles))
    dump('data/transitions.json',dict(fps=24,from_dash=dict(source='Sword_Dash',phase=0,target='Swordsman_DashSlash',target_frame=0,end_frame=22,return_to='Sword_Idle'),jump=dict(clip='Swordsman_JumpSlash',fold=5,hang=[13,16],impact=21,land=26,ready=38,vertical='root_vox',horizontal='external',optional_progress=[[0,0],[5,0],[13,.35],[16,.5],[21,.8],[26,1],[38,1]]),events='data/final_events.json',root='data/final_root.json',direction='+Z'))
    for tag in TAGS:
        r=load('reviews/'+tag+'.json');c=r['clips']
        m=read(tag);stats={};mount=0;difference=0;step=0
        for j in range(16):np.testing.assert_allclose(m.rest[j],Model().rest[j],atol=1e-5)
        support=[a for x in c.values() for a in x['support'].values()]
        with np.load('data/'+tag+'_telemetry.npz') as z:
            for n,v in c.items():
                name=names[n];t=z[n+'_seconds'];tip=z[n+'_tip'];base=z[n+'_base']
                check=(np.arange(len(t))*2+1)/768
                check=check[check<t[-1]]
                W=m.world(name,check)
                grip=W[:,9,:3,3]+W[:,9,:3,:3]@m.rest[16]
                mount=max(mount,float(np.max(np.linalg.norm(grip-W[:,16,:3,3],axis=1))))
                if tag.startswith('raw_'):difference=max(difference,float(abs(W-ref.world(name,check)).max()))
                Q=m.local(name,check)[1]
                step=max(step,float(np.degrees(2*np.arccos(np.clip(abs((Q[1:]*Q[:-1]).sum(2)),0,1))).max()))
                lengths=np.linalg.norm((tip-base)@camera(-52,20)[:2].T,axis=1)*64/112
                frames=lengths[::16][:-1]
                stats[n]=dict(tip_depth=v['tipZ'],projected_mean_64=float(frames.mean()),below_8px=int(sum(frames<8)),
                   projected_at_hits=[[round(x,3) for x in lengths[(a['hit']-2)*16:(a['hit']+1)*16:16].tolist()] for a in v['stats']],
                   hit_metrics=v['stats'],min_floor=v['floor'],blade_floor=v['prop_min'])
        result[tag]=dict(clips=len(m.clips),flags=r['errors'],mount_delta=mount,animation_delta=difference if tag.startswith('raw_') else None,
          rotation_step_deg=step,min_y=min(x['floor'] for x in c.values()),min_prop=min(x['prop_min'] for x in c.values()),
          max_slip=max(a[1] for a in support),max_support_y=max(a[0] for a in support),
          body_peak=max([a for v in c.values() for a in v['body']],default=[]),
          prop_peak=max([a for v in c.values() for a in v['prop']],default=[]),detail=stats)
    dump('reviews/study.json',result)
    for tag,x in result.items():
        d=x['detail']
        print(tag,len(x['flags']),*[round(d[k]['tip_depth'],2) for k in ('Slash_01','Slash_02','Slash_03','Thrust')],round(x['min_prop'],3),round(x['rotation_step_deg'],2))
if __name__=='__main__':main()
