"""一時ディレクトリで入力から全候補を生成し、時刻サンプル・形・構造を比較。"""
from rig import *
import tempfile,subprocess,sys,shutil
def compare(source,copy):
    a,b=Model(source),Model(copy)
    assert a.names==b.names and a.parent==b.parent and list(a.clips)==list(b.clips)
    np.testing.assert_allclose(a.ibm,b.ibm,atol=.0001)
    for left,right in zip(a.draw,b.draw):np.testing.assert_allclose(left,right,atol=.0001)
    assert len(a.draw)==len(b.draw)
    diff=0.;count=0
    for name in a.clips:
        assert abs(a.duration(name)-b.duration(name))<1e-6
        assert a.clips[name]['extras'].get('peaks')==b.clips[name]['extras'].get('peaks')
        ts=np.linspace(0,a.duration(name),max(31,round(a.duration(name)*173)+1))
        count+=len(ts)
        diff=max(diff,float(np.max(abs(a.world(name,ts)-b.world(name,ts)))))
    assert diff<.001
    return dict(joints=len(a.names),clips=len(a.clips),samples=count,max_world_delta=diff,identical_file=source.read_bytes()==copy.read_bytes())
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as dest:
        clean=Path(dest)
        for d in ('input','configs','baseline/v1','baseline/sources'):
            shutil.copytree(d,clean/d,ignore=shutil.ignore_patterns('__pycache__','short.glb','long.glb','standard.glb'))
        for f in Path('.').glob('*.py'):shutil.copy2(f,clean/f.name)
        subprocess.run([sys.executable,'generate.py'],cwd=clean,check=True)
        report={f.stem:compare(f,clean/f) for f in Path('models').glob('*.glb')}
        for p in Path('props').glob('*.glb'):assert p.read_bytes()==(clean/p).read_bytes()
        dump('reviews/reproduction.json',report)
