from rig import *
import unittest
class Tests(unittest.TestCase):
    def test_base(self):
        m=Model('models/v1.glb')
        self.assertEqual(len(m.clips),13)
        self.assertEqual(m.parent,Model().parent+[9])
    def test_clips(self):
        for tag in ['final','fixed','short','long']:
            m=Model('models/'+tag+'.glb')
            self.assertEqual(list(m.clips),list(Model('models/v1.glb').clips)+['Swordsman_Heavy','Swordsman_JumpSlash','Swordsman_DashSlash'])
            a=json.loads(Path('reviews/'+tag+'.json').read_text('utf8'))
            self.assertEqual(a['errors'],[])
            for n in list(m.clips)[4:]:
                self.assertFalse(any(k=='scale' or (tag=='fixed' and k=='translation' and j>1) for j,k in m.tracks(n)))
            np.testing.assert_allclose(m.world('Sword_Dash',[0]),m.world('Swordsman_DashSlash',[0]),atol=.001)
    def test_outputs(self):
        for f in ['viewer.html','showcase.mp4','slow.mp4','reviews/reproduction.json','reviews/raster.json','data/final_telemetry.npz']:
            self.assertTrue(Path(f).is_file())
        flags=json.loads(Path('reviews/raster.json').read_text())['flagged']
        cases=json.loads(Path('reviews/islands.json').read_text())
        self.assertEqual(len(flags),len(cases))
        for row,case in zip(flags,cases):
            self.assertEqual(row[:5],[case['clip'],case['frame'],*case['view'],case['h']])
            self.assertEqual((row[6:],case['parts'],case['isolated_4x']),([1,0,0],['Weapon_R'],0))
    def test_study(self):
        r=json.loads(Path('reviews/study.json').read_text('utf8'))
        self.assertEqual(len(r),19)
        self.assertEqual(r['final']['clips'],16)
        self.assertLess(r['final']['mount_delta'],1e-4)
        for k in ['short','long']:
            self.assertLess(r['raw_'+k]['animation_delta'],1e-4)
        for f in ['data/skeleton.json','data/transitions.json','profiles.json','reviews/selection.json']:
            self.assertTrue(Path(f).is_file())
    def test_control(self):
        for mode in 'BCD':
            for suffix in ['_poses','_events']:
                a,b=[json.loads(Path('data/same_'+k+suffix+'.json').read_text('utf8')) for k in ['A',mode]]
                for clip in a:
                    for row in (a,b):row[clip].pop('profile',None)
                    self.assertEqual(a[clip],b[clip])
    def test_validator(self):
        r=json.loads(Path('reviews/khronos.json').read_text('utf8'))
        self.assertEqual(len(r),23)
        self.assertFalse(any(i['numErrors']+i['numWarnings'] for i in r.values()))
        for v in json.loads(Path('reviews/reproduction.json').read_text()).values():
            self.assertLess(v['max_world_delta'],.001)
