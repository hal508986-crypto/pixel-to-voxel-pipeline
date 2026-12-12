"""最終版と互換版の通常速度各コマで孤立画素を調べる。"""
from evidence import *
def scan(st,tag):
    m=read(tag)
    frames=count=0
    flagged=[]
    for n in list(m.clips)[4:]:
        poses=m.world(n,np.arange(round(m.duration(n)*24))/24)@m.ibm
        frames+=len(poses)
        for i,sk in enumerate(poses):
            for az,el in VIEWS:
                for h in [64,128]:
                    pic=st.shot(sk,az,el,h,int(1.8*h),int(1.85*h),68)
                    count+=1
                    groups,area,d=gap(pic)
                    if groups:flagged.append([n,i,az,h,groups,area,d])
    return dict(frames=frames,views=len(VIEWS),samples=count,flagged=flagged)
if __name__=='__main__':
    st=Studio(Model())
    out={t:scan(st,t) for t in ('final','runtime')}
    dump('reviews/raster.json',out)
    print([(t,len(v['flagged']),v['flagged'][:4]) for t,v in out.items()])
