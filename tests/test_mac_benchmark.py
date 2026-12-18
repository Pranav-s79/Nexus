import ctypes
from pathlib import Path
import subprocess
import tempfile
import unittest

from benchmarks.mac import MODES, Word, simulate, trace


class MacBenchmark(unittest.TestCase):
    def test_trace(self) -> None:
        for p in range(0,101,25):
            for burst in (False,True):
                ops = trace(p,burst,False)
                self.assertEqual(sum(max(a,b)<16 for a,b,_ in ops),2048*p//100)
                self.assertEqual(ops,trace(p,burst,False))
                self.assertEqual([i%32 for i in range(2048)],[c for _,_,c in ops])

    def test_drain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"ref.so"
            subprocess.run(["gcc","-std=c11","-shared","-fPIC","models/reference.c",
                            "models/issue.c","-o",path],check=True)
            lib = ctypes.CDLL(str(path))
            ptr = ctypes.POINTER(Word)
            lib.issue.argtypes = [ptr,ptr,Word,ptr,ctypes.c_bool,ctypes.c_bool,ctypes.c_int]
            lib.issue.restype = Word
            with self.assertRaises(ValueError):
                simulate(lib,[(1,1,0)],5,1)
            for mode in MODES:
                self.assertEqual(simulate(lib,[],mode,0),(0,0))
                self.assertEqual(simulate(lib,[(1,1,0)],mode,2),(3,1))
                self.assertEqual(simulate(lib,[(3,2,0)]*4,mode,0),(5,0))
                ops = [(4,8,i) for i in range(4)]
                self.assertEqual(simulate(lib,ops,mode,0),(5 if mode==3 else 2,0))
                if mode!=2:
                    self.assertEqual(simulate(lib,ops+[(19,35,4)],mode,0),
                                     (6 if mode==3 else 3,0))
