"""R13: C++ 単体テスト（core/mesh/frag/phys/sidecar）をMSVCでビルドして実行する。MSVCが無い環境では省略。"""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VSWHERE = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")


@unittest.skipUnless(VSWHERE.exists(), "MSVC(vswhere) が無い環境では省略")
class CppTests(unittest.TestCase):
    def test_cpp_suites_pass(self):
        r = subprocess.run([shutil.which("pwsh") or "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(ROOT / "viewer" / "build_r13_core_test.ps1")], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
        out = (r.stdout or "") + (r.stderr or "")
        self.assertEqual(r.returncode, 0, out[-2000:])
        for name in ("core", "mesh", "frag", "phys", "sidecar"):
            self.assertIn(f"destructible_{name}_test OK", out)
