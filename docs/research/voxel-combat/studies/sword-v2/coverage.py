"""同じカメラで32px直接描画と4倍解像度の被覆サンプルを比較。骨格・メッシュの変更なし。"""
from visual import *
def reduce(im):
    a=np.asarray(im);h,w=a.shape[:2];w-=w%4;h-=h%4
    q=a[:h,:w].reshape(h//4,4,w//4,4,4).transpose(0,2,1,3,4).reshape(h//4,w//4,16,4)
    mask=q[:,:,:,3]>0
    out=(q[:,:,:,:3].astype(float)*mask[:,:,:,None]).sum(2)/np.maximum(mask.sum(2,keepdims=True),1)
    return Image.fromarray(np.dstack([out,255*(mask.sum(2)>=2)]).astype('uint8'))
def run(tag):
    m=read(tag);s=Studio(m)
    stats={};pairs=[];labels=[]
    for n,c in names.items():
        if c not in m.clips:continue
        N,peaks=timings(m,n)
        rows=[]
        def shot(sk,v,k):
            return s.shot(sk,*v,32*k,104*k,(106 if n=='JumpSlash' else 72)*k,(0,100 if n=='JumpSlash' else 65,9))
        for f,sk in enumerate(m.world(c,np.arange(N)/24)@m.ibm):
            for i,v in enumerate(VIEWS):
                a=shot(sk,v,1);b=reduce(shot(sk,v,4))
                x=metric(a);y=metric(b)
                if x[1] or y[1] or x[-1] or y[-1]:rows.append([f,i,x[1],y[1],x[-1],y[-1]])
                if any(k==f for k,_ in peaks):
                    if i==0:labels.append((n,f));pairs.append([])
                    pairs[-1].append((a,b))
        stats[n]=dict(samples=N*8,flagged=rows)
    dump('reviews/'+tag+'_32.json',stats)
    out=Image.new('RGB',(8*104+108,len(pairs)*172),BG)
    for j,row in enumerate(pairs):
        label(out,2,j*172+3,'%s %sf'%labels[j],12)
        for i,pair in enumerate(row):
            for k,im in enumerate(pair):
                y=j*172+32+64*k
                out.paste(im,(108+104*i,y-im.height//2+21),im)
                label(out,3,y+12,['1x','4x'][k],11)
    out.save('plates/'+tag+'_coverage.png')
if __name__=='__main__':
    for tag in ['final','v1']:run(tag)
