import unittest

from fpga.frames import decode, encode_batch, frame


class Frames(unittest.TestCase):
    def test_wire(self) -> None:
        self.assertEqual(frame(0,0),bytes.fromhex("a5010c0000"+"00"*12+"a8"))
        packet = frame(3,42,b"abc")
        self.assertEqual(decode(packet,3,42),b"abc"+bytes(9))
        for i in range(18):
            corrupt = bytearray(packet)
            corrupt[i] ^= 1
            with self.assertRaises(ValueError):
                decode(bytes(corrupt),3,42)
        with self.assertRaises(ValueError):
            decode(packet,3,43)
        with self.assertRaises(ValueError):
            frame(0,0,bytes(13))

    def test_batch(self) -> None:
        op = dict(op="mac",thread=7,acc=3,tag=0x1234,a=-128,b=8)
        source = dict(schema_version=1,signedness="signed",operations=[op])
        self.assertEqual(decode(encode_batch(source)[0],1,1),
                         bytes.fromhex("80ffffff080000001f043412"))
        for ops in ([],[op,op],[dict(op,thread=8)],[dict(op,acc=4)],[op]*17):
            with self.assertRaises(ValueError):
                encode_batch(dict(source,operations=ops))
