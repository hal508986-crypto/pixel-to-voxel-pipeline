"""読込済みの最終GLBと同一の座標系で、小道具だけを交換したときの床高を比較する。"""
from audit import load,Model,np,dump
from rebuild import TAGS
from collision import solids,measure

def volume():
    reports={}
    for tag in ('final','fixed','short','long','runtime'):
        m=Model('models/'+tag+'.glb')
        grid=solids(m,with_prop=True)
        reports[tag]={}
        for name in list(m.clips)[4:]:
            t=np.arange(round(m.duration(name)*96)+1)/96
            reports[tag][name]=measure(grid,m.world(name,t)@m.ibm,m,4,prop_only=True)
    dump('reviews/volume.json',reports)

def main():
    final=Model('models/final.glb')
    dump('data/skeleton.json',dict(joints=final.names,parent=final.parent,
        nodes_m=final.g['nodes'][:17],skin=final.g['skins'][0],
        bind_world_vox=final.world('Idle',[0],True)[0].tolist(),
        inverse_bind_vox=final.ibm.tolist(),vox_per_meter=70))
    defs=load('data/final_poses.json')
    events={n:dict(end=seq['timeline'][-1][0],keys=seq['timeline'],
                 peaks=final.clips['Spear_'+n]['extras'].get('peaks',[])) for n,seq in defs.items()}
    dump('data/transitions.json',dict(fps=24,events=events,
        source='Spear_JumpAttack',segments={'Spear_JumpStart':[0,18],'Spear_Land':[31,46]},
        state_path=['Spear_JumpStart','Spear_JumpAttack[18:31]','Spear_Land','Spear_Idle'],
        pose={'launch':6,'hang':[18,22],'change':26,'hit':31,'catch':34,'compress':37,'ready':46},
        root='各版の *_root.json の root_vox が GLB 内蔵分。external_mps はゲーム側で +Z に一度だけ加算。',
        optional_game_curve={'baked':False,'frames':[0,6,13,18,22,26,31,34,46],
           'horizontal_fraction':[0,0,.19,.4,.51,.73,.97,1,1],
           'extra_height_weight':[0,0,.6,1,1,.8,0,0,0],
           'note':'追加移動の例。水平変位と追加高度に各係数を掛け Root に加算。標準は両方ゼロ。変更後は再監査する。'}))
    W={}
    for name in list(final.clips)[4:]:
        t=np.arange(round(final.duration(name)*768)+1)/768
        W[name]=final.world(name,t)[:,16,1,:].copy()
    report={}
    for tag in TAGS:
        model=Model('models/'+tag+'.glb')
        r=load('reviews/'+tag+'.json')
        c=r['clips']
        grips=model.g['extras']['spear']
        support=[a for v in c.values() for a in v['support'].values()]
        with np.load('data/'+tag+'_telemetry.npz') as z:
            reach={n:float(z[n+'_tip'][:,2].max()) for n in c}
        record=dict(clips=len(model.clips),flags=r['errors'],length=grips['length'],
            rebaked_min=min(x['prop_min_y'] for x in c.values()),max_tip_z=reach,
            support_y=max(a[0] for a in support),support_slip=max(a[1] for a in support),
            worst_contact=max((a for v in c.values() for a in v['contacts']),default=None))
        for k in ('grip_vox','angle_deg','shoulder','scale','shear','step'):
            record[k]=max(a[k] for a in c.values())
        if tag in ('short','final','long'):
            p=model.points[16]@model.ibm[16,:3,:3].T+model.ibm[16,:3,3]
            floor={n:float(((mat[:,:3]@p.T).min(1)+mat[:,3]).min()) for n,mat in W.items()}
            record.update(swap_min=min(floor.values()),swap_by_clip=floor,
                nominal_offset_per_palm=abs(grips['span']-final.g['extras']['spear']['span'])/2)
        report[tag]=record
        print(tag,len(record['flags']),*[round(reach[k],2) for k in ('Thrust','Lunge')],
              round(record['rebaked_min'],3),record.get('swap_min'))
    dump('reviews/study.json',report)
    volume()
if __name__=='__main__': main()
