import os
from random import Random

import cocotb
from cocotb.handle import HierarchyObject
from cocotb.triggers import Timer


@cocotb.test()
async def check_byte_lanes(dut: HierarchyObject) -> None:
    words = int(os.environ["WORDS"])
    assert len(dut.addr) == (words - 1).bit_length()
    rng = Random(0xDADA)
    memory = bytearray(4 * words)
    initialized: set[int] = set()
    expected: int | None = None

    async def cycle(addr: int, mask: int = 0, data: int = 0, enable: bool = True) -> None:
        nonlocal expected
        dut.clk.value = 0
        dut.addr.value = addr
        dut.en.value = enable
        dut.wstrb.value = mask
        dut.wdata.value = data
        await Timer(5, unit="ns")
        if expected is not None:
            assert int(dut.rdata.value) == expected, ("before edge", addr, mask)
        if enable:
            offset = 4 * addr
            expected = (int.from_bytes(memory[offset:offset + 4], "little")
                        if addr in initialized else None)
            if mask == 15:
                initialized.add(addr)
            for lane, value in enumerate(data.to_bytes(4, "little")):
                if mask & (1 << lane):
                    memory[offset + lane] = value
        dut.clk.value = 1
        await Timer(5, unit="ns")
        if expected is not None:
            assert int(dut.rdata.value) == expected, ("after edge", addr, mask, data, enable)

    # The first read on a write to an uninitialized word is unspecified.
    for addr in range(words):
        await cycle(addr, 15, rng.getrandbits(32))
    for addr in range(words):
        await cycle(addr)
    for mask in range(16):
        addr = (words - 1) if mask % 2 else 0
        await cycle(addr, 15, 0x01234567)
        await cycle(addr, mask, 0xFEDCBA98)
        await cycle(addr, 15, 0, False)
        await cycle(addr)
    for _ in range(2048):
        await cycle(rng.randrange(words), rng.randrange(16), rng.getrandbits(32),
                    rng.randrange(4) != 0)
    for addr in range(words):
        await cycle(addr)
