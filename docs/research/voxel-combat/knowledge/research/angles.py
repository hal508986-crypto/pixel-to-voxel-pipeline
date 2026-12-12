from analyze import *
rows=[]
ctx=gl.create_standalone_context()
for k,root in roots.items():
    for tag in ['R1','R2','R3','R4','final','fixed']+(['v1'] if k=='S' else []):
        m=Model(root/('models/'+tag+'.glb'));s=Studio(m,ctx)
        for e in read('data/events.json'):
            if (e['style'],e['version'])!=(k,tag):continue
            j=m.names.index(e['part'])
            for f in [e['hit']-1,e['hit']]:
                sk=m.skin(e['clip'],f/24)
                for y,b in [(-52,20),(52,20),(-128,20),(128,20),(-90,0),(90,0),(0,0),(180,0)]:
                    mask,v=visual(s,sk,j,64,y,b)
                    rows.append(dict(style=k,version=tag,clip=e['clip'],event=e['event'],part=e['part'],frame=f,yaw=y,pitch=b,**v))
        m.tracks.cache_clear()
table('views',rows)
