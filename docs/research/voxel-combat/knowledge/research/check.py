"""元の研究フォルダなしで配布物を検査する。"""
from paths import *
import csv,re
if not __debug__:raise RuntimeError('検査には最適化オプションを外してください')
counts={'clips':657,'events':589,'edges':20,'evidence':43,'paths24':16794,'phases':23,'sensitivity':16,'views':3184,'easing':4515}
for name,count in counts.items():
    data=read('data/'+name+'.json')
    with open('data/'+name+'.csv',encoding='utf-8-sig',newline='') as f:
        records=list(csv.DictReader(f))
    if name=='easing':
        data=[dict(zip(('curve','u','progress','first','second'),[key,*item])) for key,series in data.items() for item in series]
    assert len(data)==len(records)==count,name
    for r,v in zip(records,data):
        assert r=={k:'' if x is None else str(x) for k,x in v.items()},(name,r)
manifest=read('sources/manifest.json')
hashes={k:read('sources/'+k+'.json') for k in manifest}
assert sum(len(x) for x in hashes.values())==1525
for k,x in manifest.items():
    assert x['verified']==len(hashes[k]) and x['final']==hashes[k]['models/final.glb']
    assert x['base']==hashes[k]['input/voxel_base3h_ref.glb']
ids=set()
for r in read('data/evidence.json'):
    assert r['id'] not in ids
    ids.add(r['id'])
    for ref in r['根拠'].split(';'):
        if ref[1:2]==':':assert ref[2:] in hashes[ref[0]],ref
        elif ref.startswith('figures/'):
            # 公開版では画像を原本ZIPに置き、ファイル名と保存時ハッシュを収録。
            assert Path(ref).name in read('sources/figures.json'),ref
        else:assert Path(ref).is_file(),ref
for path in HERE.rglob('*.md'):
    md=path.read_text('utf8')
    assert '\ufffd' not in md,path
    for link in re.findall(r'\]\(([^)]+)\)',md):
        if not link.startswith('https://'):assert (path.parent/link.split('#')[0]).is_file(),(path,link)
    assert set(re.findall(r'(?<![A-Za-z])(?:[XMPSH]\d\d|HUM)(?![A-Za-z0-9])',md))<=ids,path
d=read('data/replay.json')
rows=[d[k][tag] for k in 'MPS' for tag in ('R1','final')]
assert sum(r['frames'] for r in rows)==2963 and sum(r['world_samples'] for r in rows)==23032
assert all(r['clips']==16 and r['max_delta']<.001 and r['max_pixels']<4 for r in rows)
assert not any(r['clipped'] for r in read('data/views.json'))
assert len(read('data/videos.json'))==15
assert all(not r['violations'] and r['without_permissions'] for r in read('data/contracts.json').values())
q=read('data/sensitivity.json')
s={r['version']:r for r in q if r['style']=='S'}
assert s['v1']['before']<s['final']['before'] and s['v1']['at']>s['final']['at']
assert len(read('data/easing.json'))==15
assert {r['clip'] for r in read('data/phases.json')} <= {r['clip'] for r in read('data/events.json') if r['version']=='final'}
for name in ['comparison.html',SK/'references/curves.html']:
    assert '<script src=' not in Path(name).read_text('utf8')
print('配布物照合済み',counts)
