"""打点の前後1fに対する感度と、主視点・反対視点の拳の見え方。"""
from analyze import *
rows=[];edges=[]
for k,c in zip('MPS',['Martial_Punch','Spear_Thrust','Sword_Slash_01']):
    for r in read('data/events.json'):
        if r['clip']!=c or r['version'] not in ('v1','R1','R2','R3','R4','final'):continue
        tag=r['version'];h=r['hit'];m=Model(roots[k]/'models'/(tag+'.glb'))
        t=np.arange(round(m.duration(c)*384)+1)/384
        x,_=marker(k,m,m.world(c,t),m.names.index(r['part']))
        rows.append(dict(style=k,version=tag,clip=c,hit=h,**{name:kinetics(x,384,h+i)['last2'] for i,name in zip([-1,0,1],['before','at','after'])}))
        if k=='M' and tag in ('R1','final'):
            s=Studio(m)
            for f in range(5,10):
                for yaw in (-52,52):
                    sk=m.skin(c,f/24)
                    img=np.asarray(shot(s,sk,96,yaw,20,True))[:,:,0]
                    direction=1 if yaw<0 else -1
                    def edge(j):
                        xs=np.where(img==j+1)[1]
                        return int(max(xs*direction)) if len(xs) else None
                    edges.append(dict(version=tag,frame=f,yaw=yaw,height=96,hand_minus_head_px=edge(9)-edge(3) if edge(9)!=None else None,
                        left_hidden=visual(s,sk,6,96,yaw,20)[1]['occlusion']))
        m.tracks.cache_clear()
table('sensitivity',rows);table('edges',edges)
