"""出力済みパックのハッシュ一覧を作成し、展開検査可能なZIPへまとめる。"""
from pathlib import Path
import hashlib,zipfile
def pack():
    base=Path(__file__).resolve().parent
    dest=base.with_suffix('.zip')
    def keep(p):
        path=p.relative_to(base)
        if any(s.startswith('.') or s in ('__pycache__','node_modules','reference_check') for s in path.parts):return False
        if path.as_posix() in ('plates/cpp.png','SHA256SUMS'):return False
        if len(path.parts)>1:return path.parts[0] in ('input','configs','models','reviews','data','plates')
        return p.suffix in ('.py','.json','.cjs','.js','.html','.md','.txt','.mp4')
    files=sorted(p for p in base.rglob('*') if p.is_file() and keep(p))
    manifest=base/'SHA256SUMS'
    manifest.write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.relative_to(base).as_posix()+'\n' for p in files),encoding='utf8')
    with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in files+[manifest]:z.write(p,p.relative_to(base.parent))
    with zipfile.ZipFile(dest) as z:
        assert z.testzip() is None
        for p in files:
            assert z.read(p.relative_to(base.parent).as_posix())==p.read_bytes()
    print(len(files)+1,dest.stat().st_size,hashlib.sha256(dest.read_bytes()).hexdigest())
if __name__=='__main__':pack()
