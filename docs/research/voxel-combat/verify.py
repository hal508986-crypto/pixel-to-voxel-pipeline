"""索引の照合と、Gitの生成元だけを使った隔離再ビルド。Python 3.12。"""
from pathlib import Path
import argparse,hashlib,json,shutil,subprocess,sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
STUDIES={'M':('martial-v3','motion.py'),'P':('spear-v2','build.py'),'S':('sword-v2','animate.py')}
def read(p):return json.loads(p.read_text(encoding='utf8'))
CAT=read(HERE/'catalog.json')

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def identical(p,item):
    if p.stat().st_size!=item['bytes'] or sha(p)!=item['sha256']:
        raise ValueError(f'保存版とバイト列が異なります {p}')

def check_sources():
    records=read(HERE/'knowledge/sources/manifest.json')
    for k,(name,script) in STUDIES.items():
        files=read(HERE/'knowledge/sources'/f'{k}.json')
        study=HERE/'studies'/name
        archive=CAT['research'][k]
        if not (records[k]['base']==CAT['approved']['base']['sha256']==files['input/voxel_base3h_ref.glb']
                and records[k]['final']==CAT['approved'][k]['sha256']==files['models/final.glb']
                and archive['name']==records[k]['name']
                and archive['archives'][0]['sha256']==records[k]['zip_sha256']
                and archive['archives'][0]['bytes']==records[k]['zip_bytes']):
            raise ValueError(f'索引の食い違い {name}')
        packed=read(study/'SOURCE_INDEX.json')['files']
        indexed={r['path'] for r in packed}
        if not {script,'poses.py','rig.py','data/final_poses.json'}<=indexed:
            raise ValueError(f'必須ファイル未収録 {name}')
        for row in packed:
            file=study/row['path']
            if (row['source_sha256']!=files[row['path']] or
                row['packaged_sha256']!=sha(file) or
                (file.suffix=='.py' and row['source_sha256']!=row['packaged_sha256'])):
                raise ValueError(f'収録元またはパックの版違い {file}')
        for file in [ROOT/'scripts/build_voxel_base3h_ref.py',ROOT/'configs/voxel_base3h_ref_skeleton.json',ROOT/'configs/voxel_base3h_ref_animations.json']:
            rel=('input/' if file.suffix=='.py' else 'configs/')+file.name
            saved=study/rel
            if saved.read_text('utf8')!=file.read_text('utf8'):
                raise ValueError(f'現行と研究時の素体定義に差があります {rel}')
    print('研究版と採用版の対応を確認')

def common(outputs):
    import numpy as np
    sys.path.insert(0,str(HERE/'knowledge/voxel-combat-animation-skill/scripts'))
    from rig import Model
    base=Model(outputs['base'])
    names=['Idle','Walk','Dash','Jump']
    for k,path in outputs.items():
        model=Model(path)
        if (len(model.names)!={'base':16,'M':16,'P':17,'S':17}[k]
            or len(model.clips)!=(4 if k=='base' else 16)
            or list(model.clips)[:4]!=names or model.names[:16]!=base.names
            or model.parent[:16]!=base.parent or not np.array_equal(model.ibm[:16],base.ibm)
            or not np.array_equal(model.rest[:16],base.rest)):
            raise ValueError(f'共通骨格またはクリップ構成が異なります {k}')
        for name in names:
            x,y=base.tracks(name),model.tracks(name)
            if x.keys()!=y.keys() or any(not np.array_equal(x[j][i],y[j][i]) for j in x for i in (0,1)):
                raise ValueError(f'共通キーに差があります {k} {name}')
    print('人体16本の階層・レスト・逆バインドと共通4本の時刻・値が一致')

def build(dest):
    dest=dest.resolve()
    dest.mkdir(parents=True,exist_ok=False)
    check_sources()
    def run(wd,entry,*args):
        subprocess.run([sys.executable,'-B',entry,*args],cwd=wd,check=True)
    base=dest/'base'
    run(dest,ROOT/'scripts/build_voxel_base3h_ref.py','--out-dir',base)
    for key in ('skeleton','animations'):
        rel='configs/voxel_base3h_ref_'+key+'.json'
        if read(base/rel)!=read(ROOT/rel):raise ValueError(rel)
    outputs={'base':base/'voxel_base3h_ref.glb'}
    for k,(name,script) in STUDIES.items():
        wd=dest/name
        for d in ['models','input','data','props','configs']:(wd/d).mkdir(parents=True)
        for src in (HERE/'studies'/name).glob('*.py'):shutil.copyfile(src,wd/src.name)
        shutil.copyfile(outputs['base'],wd/'input/voxel_base3h_ref.glb')
        if k=='S':
            legacy=HERE.parent/'base3h-swordsman-1h'
            shutil.copytree(legacy/'sources/generators',wd/'baseline/sources/generators')
            (wd/'baseline/v1').mkdir()
            shutil.copyfile(legacy/'final_best/animations.json',wd/'baseline/v1/animations.json')
            shutil.copyfile(ROOT/'scripts/build_voxel_base3h_ref.py',wd/'input/build_voxel_base3h_ref.py')
            for src in (ROOT/'configs').glob('voxel_base3h_ref_*.json'):shutil.copyfile(src,wd/'configs'/src.name)
            run(wd,'reference.py')
        run(wd,script,'final')
        outputs[k]=wd/'models/final.glb'
    common(outputs)
    mismatch=[]
    for k,path in outputs.items():
        print(k,sha(path),path)
        if sha(path)!=CAT['approved'][k]['sha256']:mismatch.append(k)
    if mismatch:raise ValueError(f'保存版と差があります {mismatch}。画像圧縮差と構造・演技差を分けて確認してください')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group()
    group.add_argument('--build',type=Path,help='新しい作業ディレクトリを指定')
    group.add_argument('--approved',type=Path,help='取得した4本の配布ファイルがあるディレクトリ')
    a=p.parse_args()
    if a.build:build(a.build)
    else:
        check_sources()
        if a.approved:
            for item in CAT['approved'].values():identical(a.approved/item['name'],item)
            print('4ファイルのSHA-256一致')
