"""本体と装備を分離して再描画し、孤立位置の帰属と高倍率での再現性を記録。"""
from visual import *
from audit import load
def classify():
    m=read('final');s=Studio(m)
    data=[]
    for n,f,az,el,h,area,px,groups,clip in load('reviews/raster.json')['flagged']:
        sk=m.skin(names[n],f/24)
        def draw(matrix,size=h):return snap(s,matrix,size,(az,el),n)
        mask=np.array(draw(sk))[:,:,3]>0
        ids,count=components(mask,np.ones((3,3)))
        main=np.bincount(ids.ravel())[1:].argmax()+1
        island=mask&(ids!=main)
        parts=[]
        for j in range(1,17):
            test=sk.copy()
            test[1:,0,3]+=2000;test[j]=sk[j]
            if (island&(np.array(draw(test))[:,:,3]>0)).any():parts.append(m.names[j])
        hi=metric(draw(sk,h*4))
        data.append(dict(clip=n,frame=f,view=[az,el],h=h,pixels=px,xy=np.argwhere(island)[:,::-1].tolist(),parts=parts,isolated_4x=hi[1],clipped=clip))
    dump('reviews/islands.json',data)
if __name__=='__main__':classify()
