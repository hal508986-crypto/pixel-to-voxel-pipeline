from render import *
FOCUS=['Thrust','Lunge','Sweep','Combo','JumpAttack']
def timings(m,n):
    c='Spear_'+n
    N=round(m.duration(c)*24)
    return N,m.clips[c]['extras']['peaks']
def frame(st,sk,n,w,h,view=(-52,20),ratio=1):
    air=n in ('JumpAttack','JumpStart')
    scale=min(w/2.9,(h-14)/(2.8 if air else 1.98))*ratio
    return st.shot(sk,*view,scale,w,h,(0,122 if air else 62,26))
def reel(tags,file,slow=1,names=None,size=(800,720),angles=None):
    ms=[read(t) for t in tags]
    ctx=gl.create_standalone_context()
    sts=[Studio(m,ctx) for m in ms]
    names=names or [n[6:] for n in list(ms[0].clips)[4:]]
    w,h=size
    enc=ff.write_frames(file,size,fps=24,codec='libx264',pix_fmt_out='yuv420p',macro_block_size=2,output_params=['-crf','17','-preset','veryfast','-movflags','+faststart'],ffmpeg_log_level='error')
    enc.send(None)
    views=angles or [(-52,20)]*len(tags)
    width=w//len(tags)
    for count,n in enumerate(names):
        clip='Spear_'+n;N=max(timings(m,n)[0] for m in ms)*slow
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
    out=Image.new('RGB',(1440,5*168),BG)
    for i,n in enumerate(FOCUS):
        N,peaks=timings(m,n)
        c='Spear_'+n
        f=peaks[0][0]
        nums=[f-4,f-2,f-1,f,f+2,f+5]
        if n=='JumpAttack':nums=[6,14,22,f-6,f,f+5]
        if n=='Combo':nums=[peaks[0][0],peaks[0][0]+4,peaks[1][0]-2,peaks[1][0],peaks[2][0]-2,peaks[2][0]]
        for j,k in enumerate(nums):
            pic=frame(s,m.skin(c,k/24),n,240,168)
            x,y=j*240,i*168
            out.paste(pic,(x,y),pic)
            label(out,x+5,y+3,n+' '+str(k),12)
    out.save('plates/'+tag+'.png')
if __name__=='__main__':
    for tag in sys.argv[1:]:
        sequence(tag);reel([tag],'reviews/'+tag+'.mp4')
