from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from craft import *
class Tests(unittest.TestCase):
    def test_endpoints(self):
        for k in CURVES:
            self.assertAlmostEqual(ease(k,0.),0.)
            self.assertAlmostEqual(ease(k,1.),1.)
            self.assertTrue(np.all(np.diff(ease(k,np.linspace(0,1,201)))>=-1e-9))
    def test_derivatives(self):
        for k in CURVES:
            u=.42;d=1e-5
            for i in (1,2):
                self.assertAlmostEqual(ease(k,u,i),(ease(k,u+d,i-1)-ease(k,u-d,i-1))/(2*d),places=6)
    def test_time(self):
        t,v=bake([(0,[0,2]),(4,[8,1]),(6,[8,1])],['snap','smooth'],192)
        self.assertEqual(len(t),49)
        np.testing.assert_allclose(v[32:],np.tile([8,1],(17,1)))
        self.assertRaises(ValueError,bake,[(0,[0]),(0,[1])],['snap'],96)
    def test_offsets(self):
        np.testing.assert_allclose(distribute([1,0,0],4,[.75,.25]),[[3,0,0],[1,0,0]])
        self.assertRaises(ValueError,distribute,[1,1,1],2,[.7,.8])
    def test_projection(self):
        self.assertEqual(islands(np.eye(4,dtype=bool)),0)
        self.assertEqual(islands(np.array([[1,0,1]],bool)),1)
        self.assertAlmostEqual(project(np.array([0,0,112]),-90,0,64)[0],64)
    def test_constant(self):
        x=np.zeros((81,3));x[:,0]=np.arange(81)/384
        self.assertAlmostEqual(kinetics(x,384,4)['last2'],.5)
        self.assertIsNone(kinetics(x*0,384,4)['last2'])
    def test_support(self):
        self.assertAlmostEqual(support([[0,0,0],[0,0,-70]],[0,1],1),0)
        self.assertEqual(split_root([0,2,0],[0,3,0]).tolist(),[0,1,0])
