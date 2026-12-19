import ctypes as c
import os
from itertools import product
from random import Random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

Word = c.c_uint32
Row = tuple[int, ...]


@cocotb.test()
async def compare(dut) -> None:
    mode = int(os.environ["MODE"])
    size = int(os.environ["CONTEXTS"])
    rng = Random(0x4E4558)
    lib = c.CDLL(os.environ["MAC_REF"])
    ptr = c.POINTER(Word)
    lib.issue.argtypes = [ptr, ptr, Word, ptr, c.c_bool, c.c_bool, c.c_int]
    lib.issue.restype = Word
    state = (Word * 35)()
    expected: list[Row] = []
    dut.reset.value = 1
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())

    async def step(rows: list[Row], ready: bool = True, reset: bool = False) -> int:
        await FallingEdge(dut.clk)
        nonlocal expected
        assert dut.out_count.value == len(expected)
        for i, row in enumerate(expected):
            for name, value, bits in zip(("result","error","out_wide","out_ctx","out_tag"),
                                         row, (32,1,1,(size-1).bit_length(),16)):
                actual = int(dut[name].value) >> (bits*i) & ((1 << bits)-1)
                assert actual == value, (name, i, actual, row)
        dut.reset.value = reset
        dut.out_ready.value = ready
        dut.count.value = len(rows)
        for j, name in enumerate(("a","b","action","signs","ctx","tag","wide_hint","offset")):
            bits = len(dut[name]) // 4
            dut[name].value = sum(((int(row[j] == 8) if j == 6 else row[j]) &
                                   ((1 << bits)-1)) << (bits*i) for i,row in enumerate(rows))
        await Timer(1, unit="ns")
        credit = ready or not expected
        data = (Word * 32)(*(v for row in rows for v in row))
        out = (Word * 16)()
        n = lib.issue(state,data,len(rows),out,credit and not reset,True,mode)
        assert int(dut.accepted.value) == n, (rows, n)
        if reset:
            c.memset(state,0,c.sizeof(state))
            expected = []
        elif credit:
            expected = [(out[4*i],out[4*i+1],int(out[4*i+2]==8),*rows[i][4:6])
                        for i in range(n)]
        return n

    await step([(a,b,0,0,i,i,4,i) for i,(a,b) in enumerate([(4,8),(2,2),(3,1),(1,3)])])
    await step([],False)
    await step([(19,35,0,0,4,5,8,0)])
    await step([],False,True)
    if mode == 5:
        # Include holes before wide operations and replay every blocked suffix.
        cases = [(3, 5, 0), (255, 17, 0), (0, 0, 1), (0, 0, 2), (256, 1, 0)]
        for bundle in product(cases, repeat=4):
            rows = [(a,b,op,0,i,i,4,0) for i,(a,b,op) in enumerate(bundle)]
            while rows:
                issued = await step(rows)
                assert issued > 0, rows
                rows = rows[issued:]
        await step([], reset=True)
    edges = [-129,-128,-9,-8,-1,0,1,7,8,15,16,127,128,255,256,2**31]
    for _ in range(2000):
        rows = [(rng.choice(edges),rng.choice(edges),rng.choice([0]*9+[1,2,3]),
                 rng.randrange(2),rng.randrange(size),rng.randrange(16),
                 rng.choice([4,8]),rng.randrange(4)) for _ in range(rng.randrange(1,5))]
        while rows:
            rows = rows[await step(rows, rng.random() > .25):]
    for i in range(size):
        await step([(0,0,1,0,i,i,4,0)])
    await step([])
    await step([])
