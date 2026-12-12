"""小道具を持たずに合図する架空の動作で原画間補間を試す。"""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from craft import *
d=json.loads(Path(__file__).with_name('cue.json').read_text('utf8'))
t,x=bake([(k['f'],k['control']) for k in d['keys']],d['curves'],d['hz'])
print(len(t),x[0],x[-1],kinetics(x,d['hz'],d['marker']))
