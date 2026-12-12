"""無彩色のゲーム用プロップ。単体と装着版は同一の頂点列から生成。"""
from rig import *
from math import radians,cos,sin
def Z(a):
    c,s=cos(radians(a)),sin(radians(a))
    return np.array([[c,-s,0],[s,c,0],[0,0,1.]])
def palm(s):
    return Z(s*30.5)@np.array([0.,-4,0])
LENGTHS={'short':112,'standard':140,'long':168}
def spec(size):
    length=LENGTHS[size]
    tail={'short':36,'standard':44,'long':52}[size]
    span={'short':24,'standard':26,'long':28}[size]
    return dict(size=size,length=length,tail=-tail,tip=length-tail,span=span,axis=[0,0,1],units='vox',Grips={'R':-span/2,'L':span/2},palm_L=palm(1).tolist(),palm_R=palm(-1).tolist())
def geometry(d):
    # 断面の段差で細い輪郭を読みやすくする
    boxes=[]
    a,b=d['tail'],d['tip']
    def block(z,end,r,h,tone):boxes.append((z,end,r,h,tone))
    block(a,a+3,2,2,2);block(a+3,a+7,3,3,6);block(a+7,a+9,2,2,1)
    block(a+9,-22,2,2,4)
    for z in range(-22,22,4):block(z,z+4,2,2,1 if z%8==2 else 2)
    block(22,b-29,2,2,4)
    block(b-29,b-26,3,3,1);block(b-26,b-23,3,3,6)
    block(b-23,b-20,4,5,2);block(b-20,b-17,3,7,7)
    for i,h in enumerate((6,5,4,3,2)):block(b-17+3*i,b-14+3*i,2,h,7 if i<3 else 6)
    block(b-2,b,1,1,7)
    pts=[];norm=[];uv=[];idx=[]
    for z,e,r,h,tone in boxes:
        for axis in range(3):
            for sign in (1,-1):
                n=np.eye(3)[axis]*sign
                u=np.eye(3)[(axis+1)%3]
                v=np.cross(n,u)
                k=len(pts)
                for x,y in [(-1,-1),(1,-1),(1,1),(-1,1)]:
                    pts.append((n+x*u+y*v)*[r,h,(e-z)/2]+[0,0,(z+e)/2])
                    norm.append(n);uv.append([(tone+.5)/256,.5])
                idx.extend([k,k+1,k+2,k,k+2,k+3])
    return np.array(pts),norm,uv,idx
def add(m,a,kind,code=5126,box=False):
    x=np.array(a,dtype={5126:'<f4',5123:'<u2',5121:'u1'}[code])
    views=m.g['bufferViews'];acc=m.g['accessors']
    views.append(dict(buffer=0,byteOffset=len(m.b),byteLength=x.nbytes))
    m.b+=x.tobytes()+b'\0'*(-x.nbytes%4)
    r=dict(bufferView=len(views)-1,componentType=code,count=len(x),type=kind)
    if box:r.update(min=x.min(0).tolist(),max=x.max(0).tolist())
    acc.append(r)
    return len(acc)-1
def equip(m,d,static=False):
    g=m.g
    pts,n,uv,idx=geometry(d)
    if static:
        m.b=m.b[:112]
        g.update(accessors=[],bufferViews=g['bufferViews'][:1],nodes=[dict(name='Spear',mesh=0)],scenes=[dict(nodes=[0])],meshes=[dict(primitives=[])])
        del g['animations'],g['skins']
    else:
        at=palm(-1)+[0,0,d['span']/2]
        origin=at-m.ibm[9,:3,3]
        pts+=origin
        g['nodes'].insert(16,dict(name='Weapon_R',translation=(at/70).tolist()))
        g['nodes'][9]['children']=[16]
        g['scenes'][0]['nodes']=[0,17]
        skin=g['skins'][0];skin['joints'].append(16)
        mat=np.eye(4);mat[:3,3]=-origin/70
        skin['inverseBindMatrices']=add(m,np.vstack([m.arr(90),mat.T.reshape(1,16)]),'MAT4')
    attr=dict(POSITION=add(m,pts/70,'VEC3',box=True),NORMAL=add(m,n,'VEC3'),TEXCOORD_0=add(m,uv,'VEC2'))
    if not static:
        attr.update(JOINTS_0=add(m,[[16,0,0,0]]*len(pts),'VEC4',5121),WEIGHTS_0=add(m,[[1,0,0,0]]*len(pts),'VEC4'))
    g['meshes'][0]['primitives'].append(dict(attributes=attr,indices=add(m,idx,'SCALAR',5123),material=0,mode=4))
    g['extras']=dict(spear=d)
def props():
    for size in LENGTHS:
        m=Model();equip(m,spec(size),True);m.save('props/'+size+'.glb')
    dump('props/contract.json',{s:spec(s) for s in LENGTHS})
if __name__=='__main__':props()
