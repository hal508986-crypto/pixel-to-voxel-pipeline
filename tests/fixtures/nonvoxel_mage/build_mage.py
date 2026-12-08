"""Procedural non-voxel mage. Python 3 + numpy + trimesh + Pillow (preview).
Y up, +Z forward, ground y=0, metres. No voxelization, external assets, or Blender.
"""
from pathlib import Path
import numpy as np, trimesh, json, hashlib
from trimesh.visual.material import PBRMaterial
from trimesh.visual import TextureVisuals
from trimesh.exchange.gltf import export_glb
OUT=Path(__file__).resolve().parent
scene=trimesh.Scene(); parts=[]
COLORS={
 'cloth':('#285852',.0,.84), 'cloth_dark':('#193b41',0,.88),'cloth_light':('#4a8271',0,.85),
 'gold':('#c49846',.55,.37),'gold_light':('#f0ce78',.45,.4),'skin':('#e4b38c',0,.85),
 'hair':('#874d2e',0,.8),'hair_light':('#b7723e',0,.82),'boot':('#44353b',0,.83),
 'sole':('#241f29',0,.9),'eye':('#243738',0,.7),'white':('#fff0db',0,.7),'iris':('#557e69',0,.65),
 'wood':('#664431',0,.8),'wood_light':('#a37449',0,.76),'gem':('#67d3ba',.08,.28),'gem_dark':('#237d82',.15,.45),
 'belt':('#553843',0,.85),'lining':('#803d4e',0,.83)}
def rgb(name): return np.array(list(bytes.fromhex(COLORS[name][0][1:])),dtype=float)/255

def add(name,m,mat):
    m.fix_normals(); assert len(m.faces)>0 and np.isfinite(m.vertices).all()
    col,metal,rough=COLORS[mat]; rgba=[*rgb(mat),1.0]
    m.visual=TextureVisuals(material=PBRMaterial(name=mat,baseColorFactor=rgba,metallicFactor=metal,roughnessFactor=rough))
    scene.add_geometry(m,node_name=name,geom_name=name); parts.append((name,m,mat)); return m

def ell(name,center,scale,mat,sub=2,rot=None):
    m=trimesh.creation.icosphere(subdivisions=sub,radius=1.0); m.vertices*=scale
    if rot is not None: m.apply_transform(trimesh.transformations.rotation_matrix(rot[0],rot[1]))
    m.apply_translation(center); return add(name,m,mat)

def rings(name,rs,mat,n=24):
    # rings: (center, radius along X, radius along Z), axis mostly +Y
    v=[]
    for c,rx,rz in rs:
        for t in np.arange(n)*2*np.pi/n: v.append(np.array(c)+[rx*np.cos(t),0,rz*np.sin(t)])
    f=[]
    for j in range(len(rs)-1):
        for k in range(n):
            a=j*n+k;b=j*n+(k+1)%n;c=(j+1)*n+k;d=(j+1)*n+(k+1)%n
            f.extend([[a,c,b],[b,c,d]])
    v.extend([rs[0][0],rs[-1][0]]); bot=len(v)-2;top=len(v)-1
    for k in range(n):f.extend([[bot,k,(k+1)%n],[top,(len(rs)-1)*n+(k+1)%n,(len(rs)-1)*n+k]])
    return add(name,trimesh.Trimesh(vertices=v,faces=f,process=True),mat)

def tube(name,pts,radii,mat,n=12):
    pts=np.asarray(pts,dtype=float); v=[]; f=[]
    for i,p in enumerate(pts):
        d=pts[min(i+1,len(pts)-1)]-pts[max(i-1,0)];d/=np.linalg.norm(d)
        ref=np.array([0,0,1.]) if abs(d[2])<.9 else np.array([1.,0,0]); a=np.cross(d,ref);a/=np.linalg.norm(a);b=np.cross(d,a)
        for t in np.arange(n)*2*np.pi/n: v.append(p+radii[i]*(np.cos(t)*a+np.sin(t)*b))
    for j in range(len(pts)-1):
        for k in range(n):
            a=j*n+k;b=j*n+(k+1)%n;c=(j+1)*n+k;d=(j+1)*n+(k+1)%n;f.extend([[a,b,c],[b,d,c]])
    v.extend([pts[0],pts[-1]]);bot=len(v)-2;top=len(v)-1
    for k in range(n): f.extend([[bot,(k+1)%n,k],[top,(len(pts)-1)*n+k,(len(pts)-1)*n+(k+1)%n]])
    return add(name,trimesh.Trimesh(vertices=v,faces=f,process=True),mat)

def band(name,y,rx,rz,thick,mat,cx=0,cz=0,n=32):
    return rings(name,[((cx,y-thick/2,cz),rx*.97,rz*.97),((cx,y-thick*.25,cz),rx,rz),((cx,y+thick*.25,cz),rx,rz),((cx,y+thick/2,cz),rx*.97,rz*.97)],mat,n)
# Boots, robe, bodice
for sign in [-1,1]:
    x=sign*.122
    ell(f'boot_{sign}',(x,.102,.037),(.112,.102,.168),'boot')
    ell(f'sole_{sign}',(x,.035,.043),(.116,.035,.171),'sole')
    ell(f'leg_{sign}',(x,.205,-.015),(.083,.14,.083),'cloth_dark',1)
robe=[((0,.20,0),.285,.204),((0,.24,0),.288,.211),((0,.39,-.006),.248,.183),((0,.57,0),.17,.139),((0,.72,0),.155,.135)]
rings('robe_skirt',robe,'cloth',32)
band('hem',.235,.292,.214,.042,'gold',n=32)
rings('bodice',[((0,.57,0),.163,.139),((0,.72,0),.179,.142),((0,.84,0),.212,.135),((0,.94,0),.124,.102)],'cloth',24)
band('belt',.615,.178,.148,.083,'belt');ell('belt_buckle',(0,.615,.15),(.055,.043,.018),'gold',1);ell('belt_inset',(0,.615,.167),(.027,.021,.01),'gem_dark',1)
# front seams and gold emblem
for s in [-1,1]:
    tube(f'robe_trim_{s}',[(s*.065,.26,.205),(s*.055,.40,.181),(s*.042,.55,.14)], [.009,.009,.009],'gold_light',8)
# cape panel: curved wedge with finite thickness; not voxelized
# sculpt a curved draped surface, back and inner face
v=[]; nu=18; nv=14
for j in range(nv+1):
    t=j/nv; y=.90-.66*t; w=.205+.135*t
    for k in range(nu+1):
        u=2*k/nu-1; x=u*w; z=-.09-.10*t-.07*(1-u*u)+.018*np.cos(u*3*np.pi)*t
        v.append([x,y-.045*t*(1-u*u),z])
f=[]
for j in range(nv):
    for k in range(nu):
        a=j*(nu+1)+k;b=a+1;c=a+nu+1;d=c+1;f.extend([[a,b,c],[b,d,c]])
# close a thin shell
V=np.asarray(v); N=len(V); V2=V.copy();V2[:,2]+=.018; faces=f+[[c+N,b+N,a+N] for a,b,c in f]
edge=[]
for k in range(nu):edge.extend([(k,k+1),(nv*(nu+1)+k+1,nv*(nu+1)+k)])
for j in range(nv):edge.extend([((j+1)*(nu+1),j*(nu+1)),(j*(nu+1)+nu,(j+1)*(nu+1)+nu)])
for a,b in edge:faces.extend([[a,a+N,b],[b,a+N,b+N]])
add('cape',trimesh.Trimesh(vertices=np.vstack([V,V2]),faces=faces,process=True),'cloth_dark')
for s in [-1,1]:
    tube(f'cape_edge_{s}',[(s*(.205+.135*t),.90-.66*t,-.09-.10*t+.018*np.cos(3*np.pi)*t) for t in np.linspace(0,1,12)],[.009]*12,'gold',8)
# arms: right arm carries curved staff, left relaxed
for s in [-1,1]:
    if s==1: pts=[(.175,.84,0),(.258,.76,.016),(.32,.70,.076),(.38,.74,.125)]; hand=(.405,.75,.14)
    else: pts=[(-.175,.84,0),(-.255,.73,.007),(-.30,.62,.055),(-.30,.55,.095)]; hand=(-.30,.52,.10)
    tube(f'sleeve_{s}',pts,[.095,.083,.073,.071],'cloth_light',16)
    ell(f'cuff_{s}',pts[-1],(.082,.068,.073),'gold',2)
    ell(f'hand_{s}',hand,(.053,.072,.048),'skin',2)
    ell(f'clasp_{s}',(s*.148,.855,.114),(.046,.036,.018),'gold',1)
# head, hair and face
ell('neck',(0,.955,0),(.081,.10,.075),'skin',2)
ell('hair_back',(0,1.165,-.047),(.234,.269,.209),'hair',3)
ell('face',(0,1.16,.048),(.203,.222,.174),'skin',3)
for s in [-1,1]:
    ell(f'ear_{s}',(s*.199,1.16,.045),(.046,.063,.034),'skin')
    ell(f'eye_white_{s}',(s*.077,1.182,.207),(.042,.046,.014),'white')
    ell(f'iris_{s}',(s*.077,1.178,.219),(.022,.032,.009),'iris')
    ell(f'pupil_{s}',(s*.077,1.18,.227),(.012,.022,.005),'eye')
    ell(f'eye_glint_{s}',(s*.077-.006,1.19,.232),(.006,.009,.003),'white',1)
    tube(f'brow_{s}',[(s*.045,1.243,.204),(s*.075,1.253,.21),(s*.11,1.245,.196)],[.009,.011,.007],'hair',8)
    tube(f'side_hair_{s}',[(s*.15,1.35,.10),(s*.20,1.26,.094),(s*.206,1.16,.08),(s*.185,1.08,.04)],[.075,.073,.047,.013],'hair',12)
ell('nose',(0,1.144,.222),(.026,.031,.032),'skin',2)
tube('mouth',[(-.035,1.09,.205),(0,1.083,.215),(.035,1.09,.205)],[.005,.006,.005],'belt',8)
for i,(x,y,z) in enumerate([(-.12,1.30,.158),(-.056,1.31,.19),(.016,1.325,.196),(.092,1.33,.16)]):
    tube(f'fringe_{i}',[(x+.025,1.40,z-.065),(x,1.355,z),(x-.028,y,z+.025)],[.06,.055,.012],'hair_light' if i==1 else 'hair',16)
# broad hat brim and crooked crown (non-axis aligned ring centres)
rings('hat_brim',[((0,1.365,-.015),.37,.30),((0,1.392,-.015),.401,.328),((0,1.416,-.015),.39,.316),((0,1.436,-.015),.234,.196)],'cloth_dark',40)
band('brim_gold',1.398,.403,.33,.022,'gold',cz=-.015,n=40)
rings('hat_crown',[((0,1.42,-.015),.221,.18),((0,1.50,-.02),.205,.166),((-.025,1.63,-.035),.164,.133),((-.07,1.76,-.055),.113,.092),((-.15,1.85,-.02),.068,.056),((-.245,1.88,.035),.024,.022),((-.295,1.855,.065),.004,.004)],'cloth',32)
band('hat_band',1.485,.218,.181,.073,'lining',cz=-.02)
ell('hat_medallion',(0,1.49,.167),(.059,.051,.019),'gold',2);ell('hat_gem',(0,1.49,.184),(.028,.031,.012),'gem',1)
# staff: sweep, wrapped handle, forked gold crescent and crystal
pts=[(.43,.05,.14),(.425,.35,.14),(.415,.70,.14),(.43,1.02,.12),(.46,1.32,.10),(.49,1.46,.085)]
tube('staff_wood',pts,[.022,.027,.029,.03,.036,.039],'wood',14)
for y in np.linspace(.65,.86,7):band('grip_'+str(round(y,3)),y,.036,.036,.019,'wood_light',cx=.42,cz=.14,n=12)
for s in [-1,1]:
    tube(f'crown_prong_{s}',[(.49,1.43,.085),(.49+s*.10,1.51,.085),(.49+s*.145,1.62,.085),(.49+s*.12,1.72,.085),(.49+s*.062,1.755,.085)],[.031,.028,.025,.019,.008],'gold',12)
# pointed faceted gem
rings('staff_crystal',[((.49,1.49,.085),.005,.005),((.49,1.575,.085),.066,.052),((.49,1.68,.085),.065,.051),((.49,1.80,.085),.004,.004)],'gem',6)
# Normalize exact contact (no scaling)
min_y=min(m.bounds[0,1] for _,m,_ in parts)
for _,m,_ in parts:m.apply_translation([0,-min_y,0])
# Scene keeps references; explicitly reconstruct to avoid stale bounding caches
scene=trimesh.Scene()
for name,m,_ in parts:scene.add_geometry(m,node_name=name,geom_name=name)
path=OUT/'nonvoxel_mage.glb'; path.write_bytes(export_glb(scene,include_normals=True))
loaded=trimesh.load(path,force='scene',process=False)
meta={'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'parts':len(parts),'vertices':sum(len(m.vertices) for _,m,_ in parts),'triangles':sum(len(m.faces) for _,m,_ in parts),'bounds_m':scene.bounds.tolist(),'reloaded_meshes':len(loaded.geometry),'reloaded_triangles':sum(len(m.faces) for m in loaded.geometry.values()),'all_finite':all(np.isfinite(m.vertices).all() for m in loaded.geometry.values()),'all_parts_watertight':all(m.is_watertight for _,m,_ in parts),'rigged':False,'materials':'PBR base color factors; no image textures','note':'Independent overlapping closed parts, not a boolean-unioned solid.'}
(OUT/'manifest.json').write_text(json.dumps(meta,indent=2));print(json.dumps(meta,indent=2))
# CPU orthographic rasterizer, only for visual review (not the project's sprite baker).
from PIL import Image,ImageDraw

def render(yaw,size=320):
    theta=np.deg2rad(yaw); elev=np.deg2rad(30); front=np.array([np.sin(theta)*np.cos(elev),np.sin(elev),np.cos(theta)*np.cos(elev)]); right=np.array([np.cos(theta),0,-np.sin(theta)]); up=np.cross(front,right); center=np.array([0,.94,0]); ppm=size/2.30
    buf=np.zeros((size,size,4),np.uint8);zbuf=np.full((size,size),-np.inf);light=front*.65+up*.6-right*.35;light/=np.linalg.norm(light)
    for _,m,mat in parts:
        p=m.vertices-center; coords=np.column_stack((p@right*ppm+size/2,-p@up*ppm+size/2,p@front));normals=m.vertex_normals; col=rgb(mat)
        for tri in m.faces:
            a,b,c=coords[tri];x0=max(0,int(np.floor(min(a[0],b[0],c[0]))));x1=min(size-1,int(np.ceil(max(a[0],b[0],c[0]))));y0=max(0,int(np.floor(min(a[1],b[1],c[1]))));y1=min(size-1,int(np.ceil(max(a[1],b[1],c[1]))));
            if x1<x0 or y1<y0:continue
            denom=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1]);
            if abs(denom)<1e-8:continue
            yy,xx=np.mgrid[y0:y1+1,x0:x1+1];xx=xx+.5;yy=yy+.5;w0=((b[1]-c[1])*(xx-c[0])+(c[0]-b[0])*(yy-c[1]))/denom;w1=((c[1]-a[1])*(xx-c[0])+(a[0]-c[0])*(yy-c[1]))/denom;w2=1-w0-w1;z=w0*a[2]+w1*b[2]+w2*c[2];zb=zbuf[y0:y1+1,x0:x1+1];mask=(w0>=-1e-6)&(w1>=-1e-6)&(w2>=-1e-6)&(z>zb)
            if not mask.any():continue
            n=w0[mask,None]*normals[tri[0]]+w1[mask,None]*normals[tri[1]]+w2[mask,None]*normals[tri[2]];n/=np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-8); shade=.48+.52*np.maximum(n@light,0); colors=np.clip(col[None,:]*shade[:,None]*255,0,255).astype(np.uint8);sub=buf[y0:y1+1,x0:x1+1];sub[mask,:3]=colors;sub[mask,3]=255;zb[mask]=z[mask]
    return Image.fromarray(buf)
if __name__=='__main__':
    sheet=Image.new('RGB',(1280,384),(237,237,231));d=ImageDraw.Draw(sheet)
    for i,yaw in enumerate([0,90,180,270]):
        im=render(yaw); im.save(OUT/f'view_{yaw:03}.png');sheet.paste(im,(i*320,20),im);d.text((i*320+12,348),f'{yaw:03} DEG / orthographic',fill=(34,48,49))
    sheet.save(OUT/'preview.png')
