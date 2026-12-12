from pathlib import Path
import sys,unittest
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from contract import audit

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.t=np.array([0.,.5,1.,1.5,2.])
        self.d=np.zeros((5,1,3))
        self.s=np.ones_like(self.d)
        self.window=dict(clip='cue',joint='tip',start_f=.5,end_f=1.5)
    def run_case(self,**cfg):
        return audit('cue',['tip'],self.t,self.d,self.s,cfg)
    def test_subframe(self):
        self.d[1,0,0]=.2
        self.assertEqual(self.run_case()[0]['frame'],.5)
        self.assertFalse(self.run_case(offset_windows=[dict(self.window,max_vox=.2)]))
        self.assertTrue(self.run_case(offset_windows=[dict(self.window,max_vox=.1)]))
    def test_scale(self):
        self.s[2]=1.1
        cfg=dict(allow_scale=[dict(self.window,max_scale=1.1)])
        self.assertFalse(self.run_case(**cfg))
        self.s[2,0,1]=1.01
        self.assertTrue(self.run_case(**cfg))
    def test_restore(self):
        self.d[3,0,0]=.1
        cfg=dict(offset_windows=[dict(self.window,max_vox=.2)],restore_frames=[1.5])
        self.assertTrue(self.run_case(**cfg))
        self.assertRaises(ValueError,self.run_case,restore_frames=[.75])
    def test_bad_data(self):
        self.assertRaises(ValueError,self.run_case,offset_windows=[dict(self.window,joint='typo',max_vox=2)])
        self.s[0]=np.nan
        self.assertRaises(ValueError,self.run_case)
