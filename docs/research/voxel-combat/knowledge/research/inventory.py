from paths import *
import zipfile
records={}
for k,p in roots.items():
    h={}
    file=p/'SHA256SUMS'
    for line in file.read_text('utf8').splitlines():
        sha,name=line.split('  ',1)
        if not (p/name).is_file() or digest(p/name)!=sha:raise ValueError((k,name))
        h[name]=sha
    archive=p.with_suffix('.zip')
    save('sources/'+k+'.json',h)
    with zipfile.ZipFile(archive) as z:
        assert z.read(p.name+'/SHA256SUMS')==file.read_bytes()
        assert z.testzip() is None
    records[k]=dict(name=p.name,**sources[p.name],zip_bytes=archive.stat().st_size,zip_sha256=digest(archive),verified=len(h),final=h['models/final.glb'],base=h['input/voxel_base3h_ref.glb'])
    print(k,len(h),records[k]['zip_sha256'])
save('sources/manifest.json',records)
