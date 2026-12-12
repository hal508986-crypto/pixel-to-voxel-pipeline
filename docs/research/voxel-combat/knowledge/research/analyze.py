from paths import *
from inspect_pose import *
from paths import read
from craft import kinetics,support,check_motion
import csv
def table(name,rows):
    save('data/'+name+'.json',rows)
    with open('data/'+name+'.csv','w',newline='',encoding='utf-8-sig') as fp:
        w=csv.DictWriter(fp,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def marker(k,m,W,j):
    if k=='M':
        point=(m.points[j].min(0)+m.points[j].max(0))*.5
        p=(W[:,j]@m.ibm[j])[:,:3]@np.r_[point,1]
        return p,None
    d=m.g['extras']['spear'] if k=='P' else None
    a,b=([0,0,d['tip']],[0,0,d['tail']]) if d else [np.array(m.g['nodes'][i]['translation'])*70 for i in (19,18)]
    return tuple(W[:,16,:3]@np.r_[v,1] for v in [a,b])
def run(k,root,tag,ctx):
    print(k,tag,flush=True)
    m=Model(root/('models/'+tag+'.glb'));s=Studio(m,ctx)
    records=read(root/('reviews/'+tag+'.json'))['clips']
    defs={} if tag=='v1' else read(root/('data/'+tag+'_poses.json'))
    dense={} if tag=='v1' else read(root/('data/'+tag+'.json'))
    npz=root/('data/'+tag+'_telemetry.npz')
    z=np.load(npz) if npz.exists() else {}
    for name in list(m.clips)[4:]:
        n=name.split('_',1)[1];N=round(24*m.duration(name))
        meta=dict(style=k,version=tag,clip=name)
        t=np.arange(N*16+1)/384;f=t*24
        W=m.world(name,t);sk=W@m.ibm
        T=m.local(name,t)[0]
        ex=m.clips[name]['extras'];peaks=ex.get('peaks',[[i,'estimate'] for i in {'Slash_01':[11],'Slash_02':[11],'Slash_03':[13],'Combo':[9,18,27],'Thrust':[10]}.get(n,[])])
        seq=defs.get(n,{}).get('timeline',[])
        sup=records[n]['support'];vals=[list(e.values()) if isinstance(e,dict) else e for e in sup.values()]
        dash=None
        if n=='Dash':
            dash=max(support(W[(f>=a)&(f<=b),j,:3,3],t[(f>=a)&(f<=b)],1.5) for j,a,b in [(12,0,2),(12,15,16),(15,7,10)])
        delta=None
        if dense:
            src=dense[n];delta=0
            for (j,kind),(x,y) in m.tracks(name).items():
                key=(m.names[j] if k=='M' else str(j))+'.'+kind
                delta=max(delta,float(np.max(abs(y-src['tracks'][key]))),float(np.max(abs(x-src['seconds']))))
        avg=None;short=None;err=None;relative=None
        if k!='M':
            tip,tail=marker(k,m,W,16)
            lens=np.linalg.norm(project(tip-tail),axis=1)[::16][:-1]
            avg=float(lens.mean());short=int(sum(lens<8))
            relative=int(sum(lens<.35*np.linalg.norm(tip[0]-tail[0])*64/112))
            if n+'_tip' in z:
                v=z[n+'_tip'];err=float(abs(v[::round((len(v)-1)/(len(t)-1))]-tip).max())
        clips.append(dict(**meta,frames=N,hits='|'.join(str(i[0]) for i in peaks),mean_px=avg,under8_f=short,under35pct_f=relative,dash_slip=dash,
            native_support_y=max([e[0] for e in vals],default=None),native_slip=max([e[1] for e in vals],default=None),
            dense_delta=delta,telemetry_delta=err,**check_motion(m,name,t)))
        prior=None;cache={}
        for num,h in enumerate(peaks):
            hit,key=h[:2]
            if hit==0:continue
            j={'L':6,'R':9,'l':12,'r':15}[h[2]] if k=='M' else 16
            point,_=marker(k,m,W,j);part=m.names[j]
            if j not in cache:
                cache[j]=True
                for i,v in enumerate(point[::16]):traces.append(dict(**meta,part=part,frame=i,x=v[0],y=v[1],z=v[2]))
            idx=next((i for i,x in enumerate(seq) if x[0]==hit),None)
            pre=seq[idx-1][0] if idx else None
            stop=peaks[num+1][0] if num+1<len(peaks) else N
            holds=[(a,b) for (a,r),(b,l) in zip(seq,seq[1:]) if a>=hit and b<=stop and r==l]
            start,end=holds[0] if holds else (None,None)
            loc=hit*16;span=(f>hit-4)&(f<=hit)
            onset=[]
            for b in ([1,2,4,5,6] if j==6 else [1,2,13,14,15] if j==15 else [1,2,7,8,9]+([16] if k!='M' else [])):
                r=W[:,b,:3,:3];r=r/np.linalg.norm(r,axis=1,keepdims=True)
                speed=np.linalg.norm(np.gradient(r,axis=0),axis=(1,2))
                if speed[span].max()>1e-6:onset.append((float(f[span][speed[span].argmax()]),m.names[b]))
            group=[13,14,15] if j==15 else [4,5,6] if j==6 else [7,8,9]
            off=np.linalg.norm(T[loc,group]-m.rest[group],axis=1)
            front=lambda a:float((m.points[a]@sk[loc,a,2,:3]+sk[loc,a,2,3]).max())
            delta_z=front(j)-max(front(b) for b in [1,2,3])
            masks=[]
            for i in range(hit-2,hit+1):
                mask,res=visual(s,sk[i*16],j);masks.append(mask)
            shift=change(masks[0],masks[2])
            points=dict(**meta,event=key,hit=hit,part=part,interval=hit-prior if prior else None,pre_key=pre,
                to_hit=hit-pre if pre!=None else None,hold_from=start,hold_f=end-start if end else None,
                to_end=N-(end or hit) if stop==N else None,point_z=float(point[loc,2]),beyond_body=delta_z,
                offset_1=off[0],offset_2=off[1],offset_3=off[2],order='|'.join('%s@%.4g'%(b,a) for a,b in sorted(onset)),
                silhouette_change=shift,**res,**kinetics(point,384,hit))
            events.append(points);prior=hit
            if tag in ['R1','R3','final'] and n in ('Punch','Thrust','Slash_01') and (k,n) in [('M','Punch'),('P','Thrust'),('S','Slash_01')]:
                series.append((k,tag,n,[(i,shot(s,sk[i*16],105).crop((60,161,360,339))) for i in (hit-3,hit-1,hit,hit+3)]))
    if z:z.close()
    m.tracks.cache_clear()
if __name__=='__main__':
    clips=[];events=[];traces=[];series=[];ctx=gl.create_standalone_context()
    for k,p in roots.items():
        for tag in sorted(x.stem for x in (p/'models').glob('*.glb') if x.stem!='blocking'):run(k,p,tag,ctx)
    for a,b in [('clips',clips),('events',events),('paths24',traces)]:table(a,b)
    sheet=Image.new('RGB',(1320,180*len(series)),BG)
    for i,(k,tag,n,row) in enumerate(series):
        label(sheet,6,i*180+72,k+' '+tag,17);label(sheet,6,i*180+95,n,14)
        for j,(f,pic) in enumerate(row):
            xy=(120+j*300,i*180);sheet.paste(pic,xy,pic);label(sheet,*xy,str(f)+'f',14)
    sheet.save('figures/frames.png')
