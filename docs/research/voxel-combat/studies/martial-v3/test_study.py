from pathlib import Path
import numpy as np
import json
import unittest
from rig import Model, BASE

NAMES='Idle Dash Punch PalmStrike Uppercut FrontKick HighKick RoundhouseKick Combo AerialCombo DiveKick Guard'.split()
class Study(unittest.TestCase):
    def test_input(self):
        m=Model(BASE)
        self.assertEqual(len(m.points),15)
        np.testing.assert_allclose(m.skin('Idle',0,rest=True), np.tile(np.eye(4),(16,1,1)),atol=1e-5)
        self.assertAlmostEqual(max(p[:,1].max() for p in m.points.values()),112,places=4)

    def test_delivery(self):
        for tag in ['R1','R2','R3','fixed','split','scale','mixed','final']:
            m=Model('models/'+tag+'.glb')
            self.assertEqual(list(m.clips),['Idle','Walk','Dash','Jump']+['Martial_'+n for n in NAMES])
            self.assertEqual(m.g['animations'][:4],Model(BASE).g['animations'])
            for n in NAMES:
                clip='Martial_'+n
                t=m.duration(clip)
                self.assertGreater(t,0.3)
                np.testing.assert_allclose(m.skin(clip,t),m.skin(clip,0),atol=1e-5)
                if tag=='fixed':
                    for i,path in m.tracks(clip):
                        self.assertTrue(path=='rotation' or (path=='translation' and i==1))

    def test_audit(self):
        for tag in ('fixed','final','runtime'):
            a=json.loads(Path('reviews/'+tag+'.json').read_text('utf8'))
            self.assertEqual(a['errors'],[])
            self.assertEqual(len(a['clips']),12)

    def test_reject(self):
        from audit import check_contract,load
        m=Model('models/final.glb')
        rule=load('data/final_contract.json')['Punch']
        profiles=load('profiles.json')
        ts=np.array([0,7,19])/24
        T,Q,S=m.local('Martial_Punch',ts)
        def check():return check_contract(m,rule,ts,T,S,profiles)
        self.assertTrue(check()['offset_ok'])
        T[0,7,0]+=1
        self.assertFalse(check()['offset_ok'])
        self.assertFalse(check()['restored'])
        T[0,7]=m.rest[7]
        T[1,7,0]+=5
        self.assertFalse(check()['offset_ok'])
        S[1,8]=1.05
        self.assertFalse(check()['leaf_ok'])
        S[1,8]=1
        S[1,9,2]=1
        self.assertFalse(check()['leaf_ok'])

    def test_video_audit(self):
        r=json.loads(Path('reviews/raster.json').read_text('utf8'))
        self.assertEqual(r['final']['frames'],353)
        self.assertEqual(r['final']['views'],8)
        self.assertGreater(r['final']['samples'],5000)

    def test_runtime(self):
        a=Model('models/final.glb')
        b=Model('models/runtime.glb')
        for name in a.clips:
            for channel,v in a.tracks(name).items():
                if channel[1]=='scale':
                    self.assertNotIn(channel,b.tracks(name))
                else:
                    for x,y in zip(v,b.tracks(name)[channel]):np.testing.assert_array_equal(x,y)

    def test_outputs(self):
        for p in ('viewer.html','showcase.mp4','plates/final.png','data/final.json'):
            self.assertGreater(Path(p).stat().st_size,20000)
        self.assertNotIn('src="https:',Path('viewer.html').read_text('utf8'))
