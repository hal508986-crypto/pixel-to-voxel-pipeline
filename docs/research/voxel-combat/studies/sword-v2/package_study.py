"""研究フォルダをまとめ、アーカイブから読み直した全ファイルを照合する。"""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile,ZIP_DEFLATED
def main():
    root=Path(__file__).resolve().parent
    out=root.with_suffix('.zip')
    if out.exists():raise FileExistsError(out)
    manifest=root/'SHA256SUMS'
    files=sorted(f for f in root.rglob('*') if f.is_file() and f!=manifest
        and not set(f.relative_to(root).parts)&{'__pycache__','node_modules','.venv','.git','.pytest_cache'}
        and f.name not in {'temp.png','thumb.png'})
    sums={f:sha256(f.read_bytes()).hexdigest() for f in files}
    manifest.write_text(''.join(h+'  '+f.relative_to(root).as_posix()+'\n' for f,h in sums.items()),encoding='utf8',newline='\n')
    sums[manifest]=sha256(manifest.read_bytes()).hexdigest()
    def name(f):return f.relative_to(root.parent).as_posix()
    with ZipFile(out,'x',ZIP_DEFLATED,compresslevel=6) as z:
        for f in sums:z.write(f,name(f))
    with ZipFile(out) as z:
        assert len(z.namelist())==len(sums)
        for f,h in sums.items():
            assert sha256(z.read(name(f))).hexdigest()==h
    print(len(sums),out.stat().st_size,sha256(out.read_bytes()).hexdigest())
if __name__=='__main__':main()
