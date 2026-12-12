"""元フォルダに書かず、保存済みコードの作業コピーに共通ライブラリを挿入。"""
from paths import *
from render import Model,Studio,gl,np
import tempfile,subprocess,shutil
def replay(k,src,d,ctx):
    main={'M':'motion','P':'build','S':'animate'}[k]
    for f in ('models','data','input'): (d/f).mkdir()
    for name in ('motion','poses','build','prop','animate','revisions','rounds'):
        path=src/(name+'.py')
        if path.exists():shutil.copy2(path,d)
    for name in ('rig','craft'):shutil.copy2(SK/'scripts'/(name+'.py'),d)
    for base in ['voxel_base3h_ref']+(['standard'] if k=='S' else []):
        shutil.copy2(src/('input/'+base+'.glb'),d/'input')
    file=d/(main+'.py');s=file.read_text('utf8')
    swap={'u*u*(3-2*u)':'smooth','u**3*(4-3*u)':'snap','u**4*(5-4*u)':'burst','u*u*(1.8-.8*u)':'limb','u*u*(1.84-.84*u)':'cross','u*u*(1.64-.64*u)':'early','u*u*(1.16-.16*u)':'late','u+u*u*(1-u)':'exit','u*u*(2-u)':'arc','u*u*(1.55-.55*u)':'fall','u*(.82+.18*u)':'land','1-(1-u)**1.45':'climb','u**2.5':'power','np.floor(u*3)/3':'step'}
    s=s.replace('lambda x:x*x*(3-2*x)',"lambda x:E('smooth',x)").replace("if b=='spring':v=u*u","if b=='spring':v=E('spring',u)")
    for old,label in swap.items():s=s.replace(old,"E('"+label+"',u)")
    assert 'E(' in s
    file.write_text('from craft import ease as E\n'+s,encoding='utf8')
    subprocess.run([sys.executable,file.name,'R1','final'],cwd=d,check=True)
    results={}
    for tag in ('R1','final'):
        a,b=[Model(p/'models'/(tag+'.glb')) for p in (src,d)]
        assert a.names==b.names and a.parent==b.parent and list(a.clips)==list(b.clips)
        np.testing.assert_allclose(a.ibm,b.ibm,atol=1e-5)
        assert len(a.draw)==len(b.draw)
        for x,y in zip(a.draw,b.draw):np.testing.assert_allclose(x,y,atol=1e-5)
        studios=[Studio(x,ctx) for x in (a,b)]
        frames=[];peak=0;count=0
        for n in a.clips:
            assert abs(a.duration(n)-b.duration(n))<1e-6 and a.clips[n]['extras'].get('peaks')==b.clips[n]['extras'].get('peaks')
            N=round(24*a.duration(n));t=np.arange(N*8+1)/192;count+=len(t)
            w,v=a.world(n,t),b.world(n,t)
            peak=max(peak,float(abs(w-v).max()))
            for f in range(0,N+1):
                im=[np.asarray(s.shot(q[8*f]@m.ibm,-52,20,64,256,256,(0,108,14))) for s,q,m in zip(studios,[w,v],[a,b])]
                frames.append(int((im[0]!=im[1]).any(2).sum()))
        results[tag]=dict(clips=len(a.clips),world_samples=count,max_delta=peak,frames=len(frames),changed=sum(i>0 for i in frames),max_pixels=max(frames))
        assert peak<.001 and max(frames)<4,results[tag]
        print(k,tag,results[tag],flush=True)
    return results
if __name__=='__main__':
    ctx=gl.create_standalone_context();report={}
    for k,p in roots.items():
        with tempfile.TemporaryDirectory() as d:report[k]=replay(k,p,Path(d),ctx)
    save('data/replay.json',report)
