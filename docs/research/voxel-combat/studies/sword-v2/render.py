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
    def __init__(self,m,ctx=None):
        self.ctx=c=ctx or gl.create_standalone_context()
        self.prog=p=c.program(vertex_shader="""#version 330
        in vec3 pos,normal,col;in float joint;
        uniform mat4 skin[17];uniform mat3 cam;uniform vec3 scale;
        uniform vec3 center;
        out vec3 rgb;
        void main(){
          mat4 M=skin[int(joint)];
          vec3 v=cam*((M*vec4(pos,1)).xyz-center);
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
        p['center'].value=center if isinstance(center,tuple) else (0,center,0)
        p['scale'].value=(h/56/dim[0],h/56/dim[1],-.002)
        self.vao.render()
        return Image.frombytes('RGBA',dim,b.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)

def sheet():
    m=read('blocking');st=Studio(m)
    keys=m.clips['Drawings']['extras']['poses']
    out=Image.new('RGB',(1640,140*int(np.ceil(len(keys)/2))),BG)
    for i,k in enumerate(keys):
        sk=m.skin('Drawings',i/24)
        for j,v in enumerate([(0,0),(-90,0),(-50,22)]):
            p=st.shot(sk,*v,99,270,140,(0,55+sk[0,1,3],26))
            xy=(i%2*820+j*270,i//2*140)
            out.paste(p,xy,p)
            if j==0:label(out,*xy,k,14)
    out.save('plates/blocking.png')
if __name__=='__main__':sheet()
