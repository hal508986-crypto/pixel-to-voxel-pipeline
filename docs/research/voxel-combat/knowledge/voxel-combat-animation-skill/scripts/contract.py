"""一クリップ分の人体局所変位と等方拡大をフレーム時刻で検査する。"""
import numpy as np

def audit(clip,names,frames,delta,scale,contract,tol=1e-5):
    f,d,s=[np.asarray(x,float) for x in (frames,delta,scale)]
    if (f.ndim!=1 or not len(f) or not len(names) or len(set(names))!=len(names)
        or d.shape!=s.shape or d.shape!=(len(f),len(names),3)
        or not all(np.isfinite(x).all() for x in (f,d,s,tol)) or tol<0
        or np.any(np.diff(f)<=0) or contract.get('fps',24)!=24 or contract.get('units','vox')!='vox'):
        raise ValueError('時刻・配列・単位を確認')
    cap=np.zeros(d.shape[:2]);upper=np.ones_like(cap)
    for key,field,limit,minimum in [('offset_windows','max_vox',cap,0),('allow_scale','max_scale',upper,1)]:
        for row in contract.get(key,[]):
            a,b,x=row['start_f'],row['end_f'],row[field]
            if (row['clip']!=clip or row['joint'] not in names or not np.isfinite([a,b,x]).all()
                or not f[0]<=a<=b<=f[-1] or x<minimum):
                raise ValueError(row)
            j=names.index(row['joint']);mask=(f>=a)&(f<=b)
            if not mask.any():raise ValueError('許可窓内に標本なし')
            limit[mask,j]=np.maximum(limit[mask,j],x)
    for value in contract.get('restore_frames',[]):
        mask=np.isclose(f,value,rtol=0,atol=1e-7)
        if not mask.any():raise ValueError('復元時刻に標本なし')
        cap[mask]=0;upper[mask]=1
    size=np.linalg.norm(d,axis=2)
    result=[]
    for kind,err in [('offset',size-cap),('scale',s.max(2)-upper),
                     ('shrink',1-s.min(2)),('anisotropy',np.ptp(s,axis=2))]:
        for j,name in enumerate(names):
            i=int(err[:,j].argmax())
            if err[i,j]>tol:
                result.append(dict(joint=name,kind=kind,frame=float(f[i]),excess=float(err[i,j])))
    return result

def audit_model(model,clip,contract,hz=384):
    if hz<=0 or hz%24:raise ValueError('24の正の倍数が必要')
    t=np.arange(round(model.duration(clip)*hz)+1)/hz
    T,_,S=model.local(clip,t)
    return audit(clip,model.names[2:16],t*24,(T-model.rest)[:,2:16],S[:,2:16],contract)

if __name__=='__main__':
    import sys,json
    from pathlib import Path
    from rig import Model
    file,clip,config=sys.argv[1:]
    issues=audit_model(Model(file),clip,json.loads(Path(config).read_text('utf8')))
    print(json.dumps(issues,ensure_ascii=False))
    sys.exit(int(bool(issues)))
