"""正式素体専用。GLB の既存バッファを維持したままトラックを追加する。"""
from pathlib import Path
import json,struct,io
import numpy as np
from scipy.spatial.transform import Rotation
from PIL import Image
from functools import lru_cache
BASE='input/voxel_base3h_ref.glb'
def dump(file,obj):
    Path(file).write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=None if 'data/' in file else 2),encoding='utf8')

class Model:
    def __init__(self,path=BASE):
        raw=Path(path).read_bytes()
        end=20+struct.unpack_from('<I',raw,12)[0]
        self.g=g=json.loads(raw[20:end])
        self.b=raw[end+8:]
        count=len(g['skins'][0]['joints'])
        self.names=[n['name'] for n in g['nodes'][:count]]
        self.parent=[next((j for j,n in enumerate(g['nodes']) if i in n.get('children',[])),-1) for i in range(count)]
        self.rest=np.array([n['translation'] for n in g['nodes'][:count]])*70
        self.ibm=self.arr(g['skins'][0]['inverseBindMatrices']).reshape(-1,4,4).transpose(0,2,1).astype(float)
        self.ibm[:,:3,3]*=70
        self.clips={c['name']:c for c in g['animations']}
        self.points={}
        self.draw=[]
        view=g['bufferViews'][g['images'][0]['bufferView']]
        pal=np.array(Image.open(io.BytesIO(self.b[view['byteOffset']:][:view['byteLength']])).convert('RGB'))[0]
        for p in g['meshes'][0]['primitives']:
            v,n,u,j,w=[self.arr(p['attributes'][k]) for k in ('POSITION','NORMAL','TEXCOORD_0','JOINTS_0','WEIGHTS_0')]
            idx=self.arr(p['indices']).ravel()
            assert np.all(w==[1,0,0,0]) and np.all(j[:,0]==j[0,0])
            assert np.max(abs(np.linalg.norm(n,axis=1)-1))<1e-3
            bone=int(j[0,0])
            self.points[bone]=np.unique(v.astype(float)*70,axis=0)
            self.draw.append(np.column_stack((v*70,n,pal[(u[:,0]*256).astype(int)]/255.,j[:,0]))[idx].astype('f'))
    def arr(self,i):
        a=self.g['accessors'][i]
        view=self.g['bufferViews'][a['bufferView']]
        dtype=np.dtype({5126:'<f4',5121:'u1',5123:'<u2',5125:'<u4'}[a['componentType']])
        cols={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}[a['type']]
        return np.ndarray((a['count'],cols),dtype,self.b,view.get('byteOffset',0)+a.get('byteOffset',0),
                          (view.get('byteStride',cols*dtype.itemsize),dtype.itemsize))
    @lru_cache(None)
    def tracks(self,name):
        c=self.clips[name]
        tracks={}
        for ch in c['channels']:
            s=c['samplers'][ch['sampler']]
            assert s.get('interpolation','LINEAR')=='LINEAR'
            t=ch['target']
            key=t['node'],t['path']
            assert key not in tracks
            tracks[key]=(self.arr(s['input']).ravel().astype(float),self.arr(s['output']).astype(float))
        return tracks
    def duration(self,name):
        return max(x[-1] for x,y in self.tracks(name).values())
    def local(self,name,times,rest=False):
        size=len(times)
        T=np.tile(self.rest,(size,1,1))
        Q=np.zeros((size,len(self.names),4)); Q[:,:,3]=1
        S=np.ones_like(T)
        if not rest:
            for (j,k),(x,y) in self.tracks(name).items():
                i=np.clip(np.searchsorted(x,times)-1,0,len(x)-2)
                f=np.clip((times-x[i])/(x[i+1]-x[i]),0,1)[:,None]
                u,v=y[i],y[i+1]
                if k=='rotation':
                    dot=(u*v).sum(1,keepdims=True)
                    v=np.where(dot<0,-v,v)
                    a=np.arccos(np.clip(abs(dot),0,1-1e-12))
                    Q[:,j]=(np.sin(a*(1-f))*u+np.sin(a*f)*v)/np.sin(a)
                elif k=='translation': T[:,j]=70*(u+(v-u)*f)
                elif k=='scale': S[:,j]=u+(v-u)*f
        return T,Q,S
    def world(self,name,times,rest=False):
        T,Q,S=self.local(name,times,rest)
        M=np.tile(np.eye(4),(len(times),len(self.names),1,1))
        M[:,:,:3,:3]=Rotation.from_quat(Q.reshape(-1,4)).as_matrix().reshape(-1,len(self.names),3,3)*S[:,:,None,:]
        M[:,:,:3,3]=T
        for j,p in enumerate(self.parent):
            if p>=0:M[:,j]=M[:,p]@M[:,j]
        return M
    def skin(self,name,t,rest=False):
        return self.world(name,[t],rest)[0]@self.ibm
    def append(self,a):
        a=np.asarray(a,dtype='<f4')
        v=self.g['bufferViews']; acc=self.g['accessors']
        v.append(dict(buffer=0,byteOffset=len(self.b),byteLength=a.nbytes))
        self.b+=a.tobytes()
        obj=dict(bufferView=len(v)-1,componentType=5126,count=len(a),type={1:'SCALAR',3:'VEC3',4:'VEC4'}[a.shape[1]])
        if a.shape[1]==1:obj.update(min=a.min(0).tolist(),max=a.max(0).tolist())
        acc.append(obj)
        return len(acc)-1
    def add_clip(self,name,times,channels,extras):
        c=dict(name=name,channels=[],samplers=[],extras=extras)
        x=self.append(times[:,None])
        for (j,k),values in channels.items():
            c['channels'].append(dict(sampler=len(c['samplers']),target=dict(node=j,path=k)))
            c['samplers'].append(dict(input=x,output=self.append(values),interpolation='LINEAR'))
        self.g['animations'].append(c)
    def save(self,path):
        self.g['buffers'][0]['byteLength']=len(self.b)
        h=json.dumps(self.g,separators=(',',':')).encode()
        h+=b' '*(-len(h)%4)
        Path(path).write_bytes(struct.pack('<4sIII4s',b'glTF',2,28+len(h)+len(self.b),len(h),b'JSON')+h+struct.pack('<I4s',len(self.b),b'BIN\0')+self.b)
