import os
from collections.abc import Awaitable, Callable
from functools import reduce
from operator import xor
from struct import pack

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.handle import HierarchyObject
from cocotb.task import bridge, resume
from cocotb.triggers import ClockCycles, FallingEdge, Timer, with_timeout

from benchmarks.cpu_dot import run_program as dot
from benchmarks.digits import Board
from benchmarks.draw_digit import prepare
from fpga.cpu_smoke import run_program
from models.digits import load

Exchange = Callable[[bytes], Awaitable[bytes]]
# The lit segments of each digit. a is the top bar, then clockwise, g is the middle bar.
SEGMENTS = "abcdef bc abdeg abcdg bcfg acdfg acdefg abc abcdefg abcdfg".split()


def shown(dut: HierarchyObject) -> str:
    """The segments a person sees on the rightmost digit. The other three must stay dark."""
    an, seg = int(dut.an.value), int(dut.seg.value)
    assert an in (0b1111, 0b1110)
    return "" if an & 1 else "".join(c for i, c in enumerate("abcdefg") if not seg >> i & 1)


async def start(dut: HierarchyObject) -> Exchange:
    """Reset, then return a function that sends one frame and waits for the reply."""
    div = int(os.environ["DIV"])
    period_ns = 80 if div == 109 else 10
    bit_ps = round(1e12 / 115200) if div == 109 else div * period_ns * 1000
    dut.rx.value = 1
    dut.reset.value = 1
    cocotb.start_soon(Clock(dut.clk, period_ns, unit="ns").start())
    await ClockCycles(dut.clk, 6)
    dut.reset.value = 0

    async def exchange(packet: bytes) -> bytes:
        for index, byte in enumerate(packet):
            for i in range(10):
                dut.rx.value = ((512 + 2 * byte) >> i) & 1
                await Timer(bit_ps // 2 if (index, i) == (17, 9) else bit_ps, unit="ps")
        frame = bytearray()
        for _ in range(18):
            await with_timeout(FallingEdge(dut.tx), 4 * bit_ps, "ps")
            await Timer(3 * bit_ps // 2, unit="ps")
            value = 0
            for i in range(8):
                value |= int(dut.tx.value) << i
                await Timer(bit_ps, unit="ps")
            assert dut.tx.value == 1
            frame.append(value)
        return bytes(frame)

    return exchange


class SimulatedLink:
    """Stands in for the serial port, so the unchanged PC code talks to the RTL."""

    def __init__(self, exchange: Exchange) -> None:
        self.exchange = resume(exchange)
        self.reply = b""

    def write(self, packet: bytes) -> None:
        self.reply = self.exchange(packet)

    def read(self, size: int) -> bytes:
        return self.reply


@cocotb.test(skip=os.environ["DIV"] == "109")       # 2,000 frames: too slow at the real bit time
async def draw_a_digit(dut: HierarchyObject) -> None:
    exchange = await start(dut)
    model, images, labels = load()
    ink = np.zeros((280, 280), bool)                # a 7: one bar and one slanted line
    ink[60:84, 80:200] = True
    for y in range(60, 230):
        x = 190 - (y - 60) // 2
        ink[y, x - 12:x + 12] = True

    board = await bridge(Board)(SimulatedLink(exchange), model)
    assert shown(dut) == ""
    for image, digit in ((prepare(ink), 7), (images[1], labels[1])):
        answer, scores, cycles = await bridge(board.classify)(image)    # also checks every value
        dut._log.info("answer %d, %d cycles, scores %s", answer, cycles, scores)
        assert answer == digit and shown(dut) == SEGMENTS[digit]


@cocotb.test()
async def serial_cpu(dut: HierarchyObject) -> None:
    div = int(os.environ["DIV"])
    exchange = await start(dut)
    sequence = 0

    async def send(op: int, payload: bytes = b"", reject: bool = False) -> int:
        nonlocal sequence
        sequence += 1
        packet = bytes([165, 1, 12, op, sequence]) + payload.ljust(12, b"\0")
        frame = await exchange(packet + bytes([reduce(xor, packet)]))
        assert reduce(xor, frame) == 0
        assert frame[:5] == bytes([165, 1, 12, 255 if reject else op, sequence]), frame
        result = int.from_bytes(frame[5:17], "little")
        if reject or op not in (0x13, 0x16, 0x17):
            assert result == 0
        return result

    await send(0x10)
    assert await send(0x16) == 0
    for op, bad in [(0x99, b""), (0x11, pack("<I", 4096)), (0x12, pack("<I", 2)),
                    (0x13, pack("<I", 16384)), (0x14, b"\x08"), (0x14, b"\x01\x02"),
                    (0x15, b"\0\x01"), (0x16, bytes(11) + b"\1")]:
        await send(op, bad, reject=True)
    await send(0x12, pack("<II", 16380, 0xFEDA7654))
    assert await send(0x13, pack("<I", 16380)) == 0xFEDA7654
    # LW x1,0(x0); ADDI x1,x1,1; SW x1,4(x0); EBREAK
    for i, word in enumerate((0x2083, 0x108093, 0x102223, 0x100073)):
        await send(0x11, pack("<II", 4080 + 4 * i, word))
    await send(0x12, pack("<II", 0, 41))
    await send(0x14, pack("<BI", 7, 4080))
    await send(0x15, b"\x80")
    status = await send(0x16)
    assert status & 0xFFFFFF == 0 and 0 < status >> 24 < 100
    assert await send(0x17) == 3
    assert await send(0x13, pack("<I", 4)) == 42

    # Jump to self. Only status and reset may interrupt a running CPU.
    await send(0x11, pack("<II", 0, 0x6F))
    await send(0x15, b"\x01")
    assert (await send(0x16)) & 0xFFFFFF == 0x101
    for op in (0x11, 0x12, 0x13, 0x14, 0x15, 0x17):
        await send(op, reject=True)
    await send(0x10)
    assert await send(0x16) == 0
    assert await send(0x17) == 0
    await send(0x11, pack("<II", 0, 0xFFFFFFFF))
    await send(0x15, b"\x80")
    assert (await send(0x16)) & 0xFFFFFF == 0x800000
    assert await send(0x17) == 0

    if div != 109:
        # LUI x15,4; ADDI x1,x0,value; SW x1,32(x15); EBREAK
        for i, word in enumerate((0x47B7, 0, 0x0217A023, 0x100073)):
            await send(0x11, pack("<II", 4 * i, word))
        assert shown(dut) == ""
        for value in range(16):
            await send(0x11, pack("<II", 4, value << 20 | 0x93))
            await send(0x15, b"\x01")
            assert (await send(0x16)) & 0xFFFFFF == 0
            assert shown(dut) == (SEGMENTS[value] if value < 10 else "g")
        await send(0x15)                                # a run without a store keeps the digit
        assert shown(dut) == "g"
        await send(0x10)
        assert shown(dut) == ""
        for name, test, expected in (
                ("smoke", run_program(), 40), ("software dot", dot(False), 26565),
                ("MAC dot", dot(True), 1152), ("MAC lanes", dot(True, lanes=True), 1144)):
            packet = next(test)
            while True:
                reply = await exchange(packet)
                try:
                    packet = test.send(reply)
                except StopIteration as completed:
                    cycles, retired = completed.value
                    assert retired == expected, (name, retired)
                    dut._log.info("%s: %d cycles, %d retired", name, cycles, retired)
                    break
