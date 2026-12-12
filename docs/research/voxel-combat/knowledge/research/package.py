"""既存ZIPを上書きせず、ファイル単位で読み戻して照合する。"""
from paths import *
import zipfile,tempfile,subprocess
if not __debug__:raise RuntimeError('assert が必要です')
def files(base):
    return sorted(p for p in base.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc')
dest=[(src,HERE.parent/(src.name+'.zip')) for src in (SK,HERE)]
for _,out in dest:
    if out.exists():raise FileExistsError(out)
subprocess.run([sys.executable,'-B','research/check.py'],check=True)
sums=HERE/'SHA256SUMS'
assert not any(p.suffix in ('.zip','.glb') for p in files(HERE))
sums.write_text(''.join(digest(p)+'  '+p.relative_to(HERE).as_posix()+'\n' for p in files(HERE) if p!=sums),encoding='utf8',newline='\n')
for src,out in dest:
    with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for p in files(src):z.write(p,p.relative_to(src.parent).as_posix())
    with tempfile.TemporaryDirectory() as td,zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        z.extractall(td)
        for p in files(src):assert digest(p)==digest(Path(td)/p.relative_to(src.parent))
        base=Path(td)/src.name
        def test(*args):subprocess.run([sys.executable,'-B',*args],cwd=base,check=True)
        if src==SK:
            test('-m','unittest','discover','-s','tests')
            test('examples/example.py')
        else:test('research/check.py')
        print(out.name,len(z.namelist()),out.stat().st_size,digest(out))
