from analyze import *
# 区分は比較のために今回付けた解釈。原画名と時刻は出典どおり。
boundaries={'M':{'Punch':5,'PalmStrike':7,'Uppercut':6,'FrontKick':6,'HighKick':8,'RoundhouseKick':10,'Combo':3,'AerialCombo':9,'DiveKick':18},
'P':{'Thrust':6,'Lunge':7,'Sweep':8,'Heavy':18,'Combo':4,'JumpAttack':22},
'S':{'Slash_01':8,'Slash_02':6,'Slash_03':7,'Thrust':6,'Combo':5,'Heavy':16,'JumpSlash':16,'DashSlash':5}}
rows=[]
for k,p in roots.items():
    poses=read(p/'data/final_poses.json')
    for n,start in boundaries[k].items():
        seq=poses[n]['timeline'];c=next(x for x in read('data/clips.json') if x['style']==k and x['version']=='final' and x['clip'].split('_',1)[1]==n)
        hits=list(map(int,c['hits'].split('|')))
        holds=[(f,g) for (f,a),(g,b) in zip(seq,seq[1:]) if a==b and f>=hits[0] and a!='ready']
        # 斬撃は振り抜き終了から、空中は姿勢を畳み始める境界から数える
        back={('M','DiveKick'):24,('M','AerialCombo'):28,('P','JumpAttack'):31,('S','JumpSlash'):29}.get((k,n),holds[-1][1] if holds else hits[-1])
        N=c['frames']
        rows.append(dict(style=k,clip=c['clip'],preparation_f=start,release_to_first_f=hits[0]-start,markers_f=c['hits'],hold_ranges_f='|'.join('%d-%d'%v for v in holds),return_start_f=back,end_f=N,return_f=N-back,return_ms=1000*(N-back)/24,source='data/final_poses.json',keys=' '.join(str(f)+a for f,a in seq)))
table('phases',rows)
