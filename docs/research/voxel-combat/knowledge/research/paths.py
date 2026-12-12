import os,sys,json,hashlib
from pathlib import Path
HERE=Path(__file__).resolve().parents[1]
SK=HERE/'voxel-combat-animation-skill'
sys.path.insert(0,str(SK/'scripts'))
def read(path):return json.loads(Path(path).read_text('utf8'))
def save(path,d):Path(path).write_text(json.dumps(d,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')
def digest(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
sources=read(HERE/'sources/locations.json')
roots={k:Path(os.environ.get('VOXEL_STUDIES',HERE.parent))/s for k,s in zip('MPS',sources)}
os.chdir(HERE)
