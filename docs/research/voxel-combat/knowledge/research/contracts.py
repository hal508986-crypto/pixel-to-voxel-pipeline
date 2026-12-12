"""採用版3例を対象に今回作った回帰テスト。制作時の契約の上書きは行わない。"""
from paths import *
from contract import audit_model
from rig import Model
result={}
for key,clip,start,end,limits in [
    ('M','Martial_Punch',5,12,dict(UpperArm_R=1.752,Forearm_R=.384,Hand_R=.264)),
    ('P','Spear_Thrust',6,14,dict(UpperArm_R=2.688,Forearm_R=.512,UpperArm_L=2.688,Forearm_L=.512)),
    ('S','Sword_Slash_01',8,21,dict(UpperArm_R=2.916,Forearm_R=.684))]:
    m=Model(roots[key]/'models/final.glb')
    def row(j):return dict(clip=clip,joint=j,start_f=start,end_f=end)
    limits_cfg=dict(units='vox',fps=24,offset_windows=[dict(**row(j),max_vox=x) for j,x in limits.items()],
        restore_frames=[0,start,end,round(m.duration(clip)*24)],allow_scale=[dict(**row('Hand_R'),max_scale=1.36)] if key=='M' else [])
    actual=audit_model(m,clip,limits_cfg);control=audit_model(m,clip,{})
    assert not actual and control,(clip,actual,control)
    result[key]=dict(clip=clip,contract=limits_cfg,violations=actual,without_permissions=control)
save('data/contracts.json',result)
