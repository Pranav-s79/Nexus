import os
from itertools import product
from random import Random

import cocotb
from cocotb.handle import HierarchyObject
from cocotb.triggers import Timer


@cocotb.test()
async def check_dual_fetch(dut: HierarchyObject) -> None:
    words = int(os.environ["WORDS"])
    assert len(dut.addr_a) == len(dut.addr_b) == (words - 1).bit_length()
    rng = Random(0xFACE)
    memory: dict[int, int] = {}
    expected_a: int | None = None
    expected_b: int | None = None

    async def cycle(a: int, b: int, en_a: bool = True, en_b: bool = True,
                    write: bool = False) -> None:
        nonlocal expected_a, expected_b
        data = rng.getrandbits(32)
        dut.clk.value = 0
        dut.addr_a.value = a
        dut.addr_b.value = b
        dut.en_a.value = en_a
        dut.en_b.value = en_b
        dut.we_a.value = write
        dut.wdata_a.value = data
        await Timer(5, unit="ns")
        if expected_a is not None:
            assert int(dut.rdata_a.value) == expected_a, ("A before edge", a)
        if expected_b is not None:
            assert int(dut.rdata_b.value) == expected_b, ("B before edge", b)
        if en_a:
            expected_a = memory.get(a)
        if en_a and write:
            memory[a] = data
        elif en_b:
            expected_b = memory[b]
        dut.clk.value = 1
        await Timer(5, unit="ns")
        if expected_a is not None:
            assert int(dut.rdata_a.value) == expected_a, ("A after edge", a, write)
        if expected_b is not None:
            assert int(dut.rdata_b.value) == expected_b, ("B after edge", b, en_a, write)

    for addr in range(words):
        await cycle(addr, 0, en_b=False, write=True)
    for addr in range(words):
        await cycle(addr, words - 1 - addr)
    # Exhaust enables, host write intent and same/different addresses at both ends.
    for a, b in product((0, words - 1), repeat=2):
        for en_a, en_b, write in product((False, True), repeat=3):
            await cycle(b, words - 1 - b)
            await cycle(a, b, en_a, en_b, write)
            await cycle(a, a)
    for _ in range(2048):
        await cycle(rng.randrange(words), rng.randrange(words), bool(rng.getrandbits(1)),
                    bool(rng.getrandbits(1)), bool(rng.getrandbits(1)))
    for addr in range(words):
        await cycle(addr, addr)
