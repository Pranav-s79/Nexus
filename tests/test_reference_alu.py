import ctypes as c
from pathlib import Path
from random import Random
import subprocess
import tempfile
import unittest

from models.nexus import Request, execute


class ArithmeticOracle(unittest.TestCase):
    def test_v1(self) -> None:
        rng = Random(0x4e4558)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"oracle.so"
            subprocess.run(["gcc","-std=c11","-shared","-fPIC","models/reference.c",
                            "-o",path],check=True)
            alu = c.CDLL(str(path)).alu
            word = c.c_uint32
            alu.argtypes = [word,word,word,c.POINTER(word)]
            alu.restype = c.c_bool
            for opcode in range(16):
                for _ in range(1024):
                    a,b = rng.getrandbits(32),rng.getrandbits(32)
                    expected = execute(Request(a,b,opcode,0,0),4)
                    actual = word()
                    self.assertEqual(alu(a,b,opcode,c.byref(actual)),not expected.error)
                    self.assertEqual(actual.value,expected.value)
