from rig import *
import sys
sys.path[:0]=['baseline/sources/generators','input']
import build_voxel_base3h_ref as ref
from weapon_sword_1h import STANDARD_SWORD_1H,SHORT_SWORD_1H,LONG_SWORD_1H,export_standalone_weapon_glb
from swordsman_rig import export_swordsman_glb
def make():
    cfg=json.loads(Path('baseline/v1/animations.json').read_text('utf8'))
    export_swordsman_glb(ref,Path('models/v1.glb'),cfg,STANDARD_SWORD_1H)
    from weapon_sword_1h import WEAPON_PALETTE
    original=WEAPON_PALETTE.copy()
    for key,rgb in original.items():WEAPON_PALETTE[key]=(round(sum(rgb)/3),)*3
    cfg['clips']=dict(list(cfg['clips'].items())[:4])
    d={}
    for k,s in zip(['standard','short','long'],[STANDARD_SWORD_1H,SHORT_SWORD_1H,LONG_SWORD_1H]):
        d[k]=export_standalone_weapon_glb(Path('props/'+k+'.glb'),ref.greedy_mesh_part,s)
        export_swordsman_glb(ref,Path('input/'+k+'.glb'),cfg,s)
    dump('props/contract.json',d)
    WEAPON_PALETTE.update(original)
if __name__=='__main__':make()
