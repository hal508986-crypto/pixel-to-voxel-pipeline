"""Drive未接続のクローンで実行できる索引の回帰試験。"""
from pathlib import Path
import tempfile
import unittest
import verify

class Tests(unittest.TestCase):
    def test_catalog(self):
        verify.check_sources()
    def test_swapped(self):
        with tempfile.TemporaryDirectory() as path:
            p=Path(path)/'test.glb'
            p.write_bytes(b'abc')
            item=dict(name=p.name,bytes=3,sha256=verify.sha(p))
            verify.identical(p,item)
            p.write_bytes(b'acb')
            with self.assertRaises(ValueError):
                verify.identical(p,item)
    def test_originals_not_outputs(self):
        with tempfile.TemporaryDirectory() as path:
            with self.assertRaises(FileExistsError):
                verify.build(Path(path))
if __name__=='__main__':unittest.main()
