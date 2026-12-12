from render import *
from animate import names
FOCUS=list(names)[2:]
V1={'Slash_01':[11],'Slash_02':[11],'Slash_03':[13],'Thrust':[10],'Combo':[9,18,27]}
def timings(m,n):
    c=names[n]
    return round(m.duration(c)*24),m.clips[c]['extras'].get('peaks',[[x,'reference'] for x in V1.get(n,[])])
def frame(st,sk,n,w,h,view=(-52,20),ratio=1):
    air=n=='JumpSlash'
    scale=min(w/2.9,(h-14)/(2.8 if air else 1.98))*ratio
    return st.shot(sk,*view,scale,w,h,(0,100 if air else 62,9))
def reel(tags,file,slow=1,names=None,size=(800,720),angles=None):
    ms=[read(t) for t in tags]
    ctx=gl.create_standalone_context()
    sts=[Studio(m,ctx) for m in ms]
    names=names or [n for n in globals()['names'] if globals()['names'][n] in ms[0].clips]
    w,h=size
    enc=ff.write_frames(file,size,fps=24,codec='libx264',pix_fmt_out='yuv420p',macro_block_size=2,output_params=['-crf','17','-preset','veryfast','-movflags','+faststart'],ffmpeg_log_level='error')
    enc.send(None)
    views=angles or [(-52,20)]*len(tags)
    width=w//len(tags)
    for count,n in enumerate(names):
        clip=globals()['names'][n];N=max(timings(m,n)[0] for m in ms)*slow
        frames=[m.world(clip,np.arange(N)/24/slow)@m.ibm for m in ms]
        for f in range(N):
            im=Image.new('RGB',size,BG)
            label(im,20,15,'%02d   %s'%(count+1,n),24,'#ecf2fa')
            label(im,w-120,21,'%g x'%(1/slow),18)
            for j,(tag,view) in enumerate(zip(tags,views)):
                x=j*width
                pic=frame(sts[j],frames[j][f],n,width,h-82,view)
                im.paste(pic,(x,48),pic)
                label(im,x+18,h-30,tag+'   '+str(view[0])+' deg',15)
            ImageDraw.Draw(im).rectangle((0,h-4,w*(f+1)/N,h),fill='#69dbca')
            enc.send(im.tobytes())
    enc.close()
def sequence(tag):
    m=read(tag);s=Studio(m)
    out=Image.new('RGB',(1440,130*len(FOCUS)),BG)
    for i,n in enumerate(FOCUS):
        if names[n] not in m.clips:continue
        N,peaks=timings(m,n)
        f=peaks[0][0] if peaks else 5
        nums=[f-5,f-3,f-2,f-1,f,f+1,f+2,f+4,f+6,N-3]
        if n=='JumpSlash':nums=[5,10,15,18,19,20,21,23,26,32]
        if n=='Combo':nums=[5,7,8,11,15,18,21,25,29,33]
        for j,k in enumerate(nums):
            pic=frame(s,m.skin(names[n],k/24),n,144,130,ratio=1.48)
            x,y=j*144,i*130
            out.paste(pic,(x,y),pic);label(out,x+3,y+3,n+' '+str(k),10)
    out.save('plates/'+tag+'.png')
if __name__=='__main__':
    for tag in sys.argv[1:]:
        sequence(tag);reel([tag],'reviews/'+tag+'.mp4')
