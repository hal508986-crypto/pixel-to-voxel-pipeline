"""実画素の8近傍成分と関節オフセットの投影量を別々に測る。"""
from stage import *
from scipy.ndimage import label as components
import csv
SIZES=[32,64,96,128,256,384]
def metric(im):
    mask=np.asarray(im)[:,:,3]>0
    ids,count=components(mask,np.ones((3,3)))
    area=np.sort(np.bincount(ids.ravel())[1:])[:-1]
    edge=mask[0].any() or mask[-1].any() or mask[:,0].any() or mask[:,-1].any()
    return [int(mask.sum()),int(area.sum()),int((area>=3).sum()),int(edge)]
def snap(s,sk,h,a,n):
    air=n in ('JumpAttack','JumpStart')
    return s.shot(sk,*a,h,int(3.3*h),int((3.3 if air else 2.25)*h),(0,123 if air else 65,18))
def per_model(m,s,tag,writer):
    for clip in list(m.clips)[4:]:
        n=clip[6:];N,peaks=timings(m,n)
        if tag!='final' and n not in FOCUS:continue
        key=peaks or [[{'JumpStart':16,'Land':6,'Guard':10}.get(n,4),n]]
        for f,k in key:
            if tag!='final' and f!=key[-1][0]:continue
            t=np.array([f/24])
            W=m.world(clip,t)[0];sk=W@m.ibm
            diff=m.local(clip,t)[0][0]-m.rest
            diff=diff[4:10]
            offsets=(W[m.parent[4:10],:3,:3]@diff[:,:,None])[:,:,0]
            for h in SIZES if tag=='final' else [64,128]:
                out=None
                for i,v in enumerate(VIEWS):
                    pic=snap(s,sk,h,v,n)
                    w,b=pic.size
                    if out is None:out=Image.new('RGB',(w*4,b*2),BG)
                    out.paste(pic,(i%4*w,i//4*b),pic)
                    proj=np.linalg.norm(offsets@camera(*v)[:2].T,axis=1).max()*h/112
                    writer.writerow([tag,n,f,*v,h,proj,*metric(pic)])
                if tag=='final' or h==64:out.save(f'plates/views/{tag}_{n}_{f}_{h}.png')
def scan(m,s):
    total=0;bad=[];clips={}
    for clip in list(m.clips)[4:]:
        n=clip[6:];N,_=timings(m,n)
        poses=m.world(clip,np.arange(N)/24)@m.ibm
        clips[n]=N
        for f,sk in enumerate(poses):
            for h in [64,128]:
                for v in VIEWS:
                    r=metric(snap(s,sk,h,v,n))
                    if r[1] or r[3]:bad.append([n,f,*v,h,*r])
                    total+=1
    dump('reviews/raster.json',dict(samples=total,counts=clips,flagged=bad))
def grid(models,tags,title):
    w,h=304,222
    im=Image.new('RGB',(len(tags)*w,5*h+44),BG)
    for j,tag in enumerate(tags):
        m,s=models[tag];label(im,j*w+12,10,tag,18)
        for i,n in enumerate(FOCUS):
            f=timings(m,n)[1][-1][0]
            if n=='JumpAttack':f-=1
            sk=m.skin('Spear_'+n,f/24)
            pic=s.shot(sk,-52,20,107,w,h,(0,55+sk[0,1,3],32))
            x,y=j*w,44+i*h
            im.paste(pic,(x,y),pic);label(im,x+10,y+4,n+'  '+str(f)+'f',13,'#bdcedb')
            ImageDraw.Draw(im).line((x,y,x+w,y),fill='#314358')
    im.save('plates/'+title+'.png')
def main():
    Path('plates/views').mkdir(exist_ok=True)
    ctx=gl.create_standalone_context();models={}
    with open('reviews/projection.csv','w',newline='',encoding='utf8') as fp:
        writer=csv.writer(fp);writer.writerow('tag clip frame yaw elevation h projected_offset_px visible_area_px isolated_px groups_ge3 clipped'.split())
        for path in sorted(Path('models').glob('*.glb')):
            tag=path.stem
            if tag=='blocking':continue
            m=read(tag);s=Studio(m,ctx)
            models[tag]=m,s
            per_model(m,s,tag,writer)
    grid(models,['R1','R2','R3','R4','final'],'comparison')
    grid(models,['same_'+k for k in 'ABCD'],'control')
    grid(models,['fit_'+k for k in 'ABCD'],'tuned')
    grid(models,['short','final','long'],'sizes')
    scan(*models['final'])
if __name__=='__main__':main()
