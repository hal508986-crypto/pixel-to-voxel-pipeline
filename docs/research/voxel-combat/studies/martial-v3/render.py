"""実GLBの同一縮尺・正投影撮影。透明背景の輪郭を連結性測定にも使う。"""
from rig import *
import moderngl as gl
from PIL import ImageDraw,ImageFont,ImageFilter
import imageio_ffmpeg as ff
from math import radians,sin,cos
import sys
BG='#101a25'
def font(size):
    for name in ('consolab.ttf','DejaVuSansMono.ttf','Arial.ttf'):
        try:return ImageFont.truetype(name,size)
        except OSError:pass
    return ImageFont.load_default(size=size)
def label(im,x,y,s,size=15,color='#90ead8'):
    ImageDraw.Draw(im).text((x,y),s,fill=color,font=font(size))
def read(tag):
    return Model('models/'+tag+'.glb')
def camera(az,el):
    a,e=radians(az),radians(el)
    return np.array([[cos(a),0,-sin(a)],[-sin(e)*sin(a),cos(e),-sin(e)*cos(a)],[cos(e)*sin(a),sin(e),cos(e)*cos(a)]])
VIEWS=[(-50,22),(50,22),(-130,22),(130,22),(-90,0),(90,0),(0,0),(180,0)]
class Studio:
    def __init__(self,m):
        self.ctx=c=gl.create_standalone_context()
        self.prog=p=c.program(vertex_shader="""#version 330
        in vec3 pos,normal,col;in float joint;
        uniform mat4 skin[16];uniform mat3 cam;uniform vec3 scale;
        uniform float center;
        out vec3 rgb;
        void main(){
          mat4 M=skin[int(joint)];
          vec3 v=cam*((M*vec4(pos,1)).xyz-vec3(0,center,0));
          vec3 n=normalize(cam*mat3(M)*normal);
          float diffuse=dot(n,normalize(vec3(-.45,.78,.44)));
          rgb=col*(.62+.22*n.y+.12*n.z+.26*max(diffuse,0.))+.045;
          gl_Position=vec4(v*scale,1);
        }""",fragment_shader="""#version 330
        in vec3 rgb;out vec4 color;void main(){color=vec4(rgb,1);}
        """)
        self.vao=c.vertex_array(p,[(c.buffer(np.vstack(m.draw).tobytes()),'3f 3f 3f 1f','pos','normal','col','joint')])
        c.enable(gl.DEPTH_TEST)
        self.buffers={}
    def shot(self,skin,az=-50,el=22,h=128,w=None,height=None,center=61):
        dim=w or int(1.85*h),height or int(1.72*h)
        if dim not in self.buffers:self.buffers[dim]=self.ctx.simple_framebuffer(dim,components=4)
        b=self.buffers[dim];b.use();b.clear()
        p=self.prog
        p['skin'].write(skin.transpose(0,2,1).astype('f').tobytes())
        p['cam'].write(camera(az,el).T.astype('f').tobytes())
        p['center'].value=center
        p['scale'].value=(h/56/dim[0],h/56/dim[1],-.004)
        self.vao.render()
        return Image.frombytes('RGBA',dim,b.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
def strip(st,tag,blocking=False):
    m=read(tag)
    defs=json.loads(Path('data/'+tag+'_poses.json').read_text('utf8'))
    keys={}
    for n,v in defs.items():
        for f,k in v['timeline']:
            if blocking or v['poses'][k]['hit'] or k in ('ready','block','runA','apex','arc','knee','dip','land'):
                keys.setdefault(k,(n,f))
    W,H=168,158
    out=Image.new('RGB',(W*9,H*((len(keys)+2)//3)),BG)
    for i,(k,(n,f)) in enumerate(keys.items()):
        skin=m.skin('Martial_'+n,f/24)
        x=i%3*W*3;y=i//3*H
        for j,a in enumerate([(0,0),(-90,0),(-50,22)]):
            pic=st.shot(skin,*a,96,W,H,69)
            out.paste(pic,(x+j*W,y),pic)
        label(out,x+6,y+4,k,14)
        ImageDraw.Draw(out).line((x,y+H-1,x+3*W,y+H-1),fill='#314358')
    out.save('plates/'+tag+'.png')
def video(st,tags,file,names=None,slow=1,size=(800,600),angles=None):
    ms=[read(t) for t in tags]
    if names is None:names=[n[8:] for n in ms[0].clips if n.startswith('Martial_')]
    w,h=size
    enc=ff.write_frames(file,size,fps=24,codec='libx264',pix_fmt_out='yuv420p',macro_block_size=2,output_params=['-crf','17','-preset','veryfast','-movflags','+faststart'],ffmpeg_log_level='error')
    enc.send(None)
    views=angles or [(-52,21)]*len(tags)
    width=w//len(ms)
    for count,n in enumerate(names):
        clip='Martial_'+n
        N=round(ms[0].duration(clip)*24*slow)
        frames=[m.world(clip,np.linspace(0,m.duration(clip),N,endpoint=False))@m.ibm for m in ms]
        for f in range(N):
            im=Image.new('RGB',size,BG)
            label(im,24,18,'%02d   %s'%(count+1,n),min(32,w//22),'#e6f0f9')
            label(im,w-106,24,'%g x'%(1/slow),18)
            for j,(tag,view) in enumerate(zip(tags,views)):
                x=j*width
                scale=min(width*.64,h*.46)
                pic=st.shot(frames[j][f],*view,scale,width,h-74,68)
                im.paste(pic,(x,50),pic)
                label(im,x+22,h-40,tag+'  /  '+str(view[0])+' deg',16)
            ImageDraw.Draw(im).rectangle((0,h-6,w*(f+1)/N,h),fill='#69dbca')
            enc.send(im.tobytes())
    enc.close()
if __name__=='__main__':
    s=Studio(Model())
    for tag in sys.argv[1:]:
        strip(s,tag,tag=='blocking')
        if tag!='blocking':video(s,[tag],'reviews/'+tag+'.mp4')
