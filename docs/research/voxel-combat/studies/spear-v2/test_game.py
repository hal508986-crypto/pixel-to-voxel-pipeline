from rig import *
import unittest
N='Idle Walk Dash Guard Thrust Lunge Sweep Heavy Combo JumpStart JumpAttack Land'.split()
class Check(unittest.TestCase):
    def test_pose(self):
        m=Model('models/blocking.glb')
        self.assertEqual(len(m.names),17)
        self.assertEqual(m.parent[-1],9)
        np.testing.assert_allclose(m.skin('Idle',0,True),np.tile(np.eye(4),(17,1,1)),atol=1e-5)
        self.assertAlmostEqual(np.ptp(m.points[16][:,2]),140,places=4)
    def test_study(self):
        for tag in ('final','runtime','fixed','short','long'):
            m=Model('models/'+tag+'.glb')
            self.assertEqual(list(m.clips),list(Model().clips)+['Spear_'+k for k in N])
            self.assertEqual(m.g['animations'][:4],Model().g['animations'])
            for k in N:
                a='Spear_'+k
                self.assertTrue(m.duration(a)>.3)
                if tag in ('runtime','fixed'):
                    self.assertFalse(any(path=='scale' for j,path in m.tracks(a)))
                if tag=='fixed':
                    self.assertFalse(any(path=='translation' and 1<j<16 for j,path in m.tracks(a)))
            self.assertGreater(m.world('Spear_JumpAttack',np.linspace(0,m.duration('Spear_JumpAttack'),100))[:,0,1,3].max(),112)
    def test_quality(self):
        for tag in ('final','runtime','fixed','short','long'):
            a=json.loads(Path('reviews/'+tag+'.json').read_text('utf8'))
            self.assertEqual(a['errors'],[])
            self.assertEqual(len(a['clips']),12)
    def test_files(self):
        for f in ('viewer.html','showcase.mp4','slow.mp4','plates/comparison.png','data/final.json','data/final_telemetry.npz'):
            self.assertGreater(Path(f).stat().st_size,10000)
    def test_transitions(self):
        for tag in ('final','fixed','runtime','short','long'):
            m=Model('models/'+tag+'.glb')
            for key,offset in [('JumpStart',0),('Land',31)]:
                t=np.arange(round(m.duration('Spear_'+key)*192)+1)/192
                np.testing.assert_allclose(m.world('Spear_'+key,t),m.world('Spear_JumpAttack',t+offset/24),atol=.0005)
    def test_rebuild(self):
        a=json.loads(Path('reviews/reproduction.json').read_text('utf8'))
        self.assertEqual(len(a),18)
        for entry in a.values():self.assertLess(entry['max_world_delta'],.001)
    def test_control(self):
        for key in ('A','B','C','D'):
            src=json.loads(Path('data/same_A_poses.json').read_text('utf8'))
            sample=json.loads(Path('data/same_'+key+'_poses.json').read_text('utf8'))
            for name in N:
                for field in ('timeline','curve','poses'):self.assertEqual(src[name][field],sample[name][field])
    def test_raster(self):
        a=json.loads(Path('reviews/raster.json').read_text('utf8'))
        self.assertEqual(a['flagged'],[])
        self.assertEqual(a['samples'],sum(a['counts'].values())*16)
    def test_prop(self):
        contacts=json.loads(Path('reviews/volume.json').read_text('utf8'))
        self.assertEqual(set(contacts),{'final','runtime','fixed','short','long'})
        for tag,clips in contacts.items():
            self.assertEqual(len(clips),12)
            for c in clips.values():
                for entry in c:
                    self.assertIn('Weapon_R',entry[1:3])
                    self.assertTrue(set(entry[1:3]) <= {'Weapon_R','Forearm_R','Forearm_L','UpperArm_L','UpperArm_R'})
                    self.assertLess(entry[0],10)
        data=json.loads(Path('reviews/study.json').read_text('utf8'))
        self.assertLess(data['long']['swap_min'],0)
        self.assertGreater(data['long']['rebaked_min'],0)
        self.assertEqual(data['final']['clips'],16)
