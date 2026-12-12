"""同縮尺の比較、投影オフセットとラスタ上の離隔を別の列へ保存。"""
from render import *
from scipy.ndimage import label as components,distance_transform_edt
from audit import limbs
SIZES=[32,64,96,128,256,384]
FOCUS=['Punch','HighKick','RoundhouseKick','Combo','DiveKick']
CONTROL=['R1','subtle','split','single','scale','mixed','extreme']
TUNED=['tuned_fixed','tuned_split','tuned_scale','tuned_mixed','fixed','final']
def gap(pic):
    mask=np.asarray(pic)[:,:,3]>0
    idx,count=components(mask,structure=np.ones((3,3)))
    sizes=np.bincount(idx.ravel())[1:]
    big=sizes.argmax()+1
    other=np.flatnonzero(sizes>=3)+1
    other=other[other!=big]
    if len(other):
        d=distance_transform_edt(idx!=big)
        return [int(len(other)),int(sizes[other-1].sum()),round(max(float(d[idx==j].min()) for j in other)-1,2)]
    return [0,0,0.]
def key(m,n):
    name='Martial_'+n
    peaks=m.clips[name]['extras']['peaks']
    return peaks[-1] if peaks else [dict(Idle=0,Dash=2,Guard=4)[n],n,'']
def catalog(st,tag,names,sizes):
    m=read(tag)
    data=[]
    for n in names:
        name='Martial_'+n
        f,k,part=key(m,n)
        ts=[f/24]
        W=m.world(name,ts)[0];skin=W@m.ibm
        T,Q,S=m.local(name,ts)
        if part:
            j=limbs[part]
            p=m.points[j+2]@skin[j+2,:3,:3].T+skin[j+2,:3,3]
            moves=np.array([W[m.parent[i],:3,:3]@(T[0,i]-m.rest[i]) for i in range(j,j+3)])
        for h in sizes:
            w=int(1.8*h);height=int(1.85*h)
            out=Image.new('RGB',(4*w,2*height),BG)
            for v,(az,el) in enumerate(VIEWS):
                pic=st.shot(skin,az,el,h,w,height,68)
                out.paste(pic,(v%4*w,v//4*height),pic)
                assert pic.getbbox() and min(pic.getbbox()[:2])>0 and pic.getbbox()[2]<w and pic.getbbox()[3]<height,(tag,n,h,az)
                if part:
                    cam=camera(az,el)
                    offs=float(np.linalg.norm(moves@cam[:2].T,axis=1).max()*h/112)
                    extent=float((p@cam[0]*(-1 if az>0 else 1)).max()*h/112)
                    data.append([tag,n,f,h,az,el,round(float(p[:,2].max()),3),round(extent,2),round(offs,2),*gap(pic)])
            out.save(f'plates/views/{tag}_{n}_{h}.png')
    return data
def compare(st,tags,names,filename):
    models=[read(t) for t in tags]
    w,h=238,235
    im=Image.new('RGB',(len(tags)*w,len(names)*h+42),BG)
    for i,(tag,m) in enumerate(zip(tags,models)):
        label(im,i*w+13,10,tag,18)
        for j,n in enumerate(names):
            f,k,_=key(m,n)
            pic=st.shot(m.skin('Martial_'+n,f/24),-52,21,142,w,h,66)
            x,y=i*w,42+j*h
            im.paste(pic,(x,y),pic)
            label(im,x+9,y+5,n+'  f'+str(f),13,'#aabccc')
            ImageDraw.Draw(im).line((x,y,x+w,y),fill='#344657')
    im.save('plates/'+filename+'.png')
def matrices(st):
    Path('plates/views').mkdir(exist_ok=True)
    rows=[]
    for tag in CONTROL+TUNED+['R2','R3','R4']:
        names=[n[8:] for n in list(read(tag).clips)[4:]] if tag=='final' else FOCUS if tag in ('R1','R2','R3','R4','fixed') else FOCUS[:2]
        rows+=catalog(st,tag,names,SIZES)
    import csv
    with open('reviews/projection.csv','w',newline='',encoding='utf8') as fp:
        out=csv.writer(fp)
        out.writerow('tag name frame px yaw pitch forward_vox screen_extent_px projected_joint_delta_px isolated_groups isolated_area_px widest_to_body_px'.split())
        out.writerows(rows)
    compare(st,CONTROL,FOCUS[:2],'controlled')
    compare(st,TUNED,FOCUS[:2],'optimized')
    compare(st,['R1','R2','R3','R4','final'],FOCUS,'rounds')
    compare(st,['R1','final'],FOCUS[:2],'summary')
def films(st):
    video(st,['final'],'showcase.mp4',size=(960,960))
    video(st,['final','final'],'reviews/slow.mp4',FOCUS,4,(1280,720),[(-52,21),(-90,0)])
    video(st,['R1','final'],'reviews/before_after.mp4',FOCUS,1,(1280,720))
    for speed in [1,4]:
        video(st,['R1','split','scale','mixed'],'reviews/controlled_'+str(speed)+'.mp4',FOCUS[:2],speed,(1440,520))
        video(st,['smooth','step','final'],'reviews/timing_'+str(speed)+'.mp4',FOCUS,speed,(1440,600))
if __name__=='__main__':
    st=Studio(Model())
    if 'matrix' in sys.argv:matrices(st)
    if 'video' in sys.argv:films(st)
