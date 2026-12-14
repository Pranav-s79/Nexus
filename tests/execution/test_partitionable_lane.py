import os
from itertools import product
from random import Random

import cocotb
from cocotb.handle import HierarchyObject
from cocotb.triggers import Timer


def pack(fields: tuple[int, ...], width: int) -> int:
    return sum(value << (index * width) for index, value in enumerate(fields))


@cocotb.test()
async def arithmetic_and_carry_boundaries(dut: HierarchyObject) -> None:
    width = int(os.environ["SLICE_WIDTH"])
    slices = int(os.environ["SLICES"])
    mask = (1 << width) - 1
    zero = (0,) * slices
    ones = (mask,) * slices
    joined = ((1 << slices) - 1) ^ 1

    async def check(a: tuple[int, ...], b: tuple[int, ...], op: tuple[int, ...], join: int) -> None:
        dut.a.value = pack(a, width)
        dut.b.value = pack(b, width)
        dut.opcode.value = pack(op, 3)
        dut.join_previous.value = join
        values: list[int] = []
        carries: list[int] = []
        carry = 0
        for index, (left, right, opcode) in enumerate(zip(a, b, op, strict=True)):
            cin = carry if join & (1 << index) else int(opcode == 1)
            carry = 0
            match opcode:
                case 0:
                    value = left + right + cin
                    carry = int(value > mask)
                case 1:
                    value = left - right - (1 - cin)
                    carry = int(value >= 0)
                case 2:
                    value = left & right
                case 3:
                    value = left | right
                case 4:
                    value = left ^ right
                case _:
                    value = 0
            values.append(value & mask)
            carries.append(carry)
        await Timer(1, unit="ns")
        actual = int(dut.result.value), int(dut.carry.value)
        assert actual == (pack(tuple(values), width), pack(tuple(carries), 1)), (a, b, op, join, actual)

    # Carry and borrow through the whole lane, then isolate each slice.
    for join in (joined, 0):
        await check(ones, (1, *zero[1:]), zero, join)
        await check(zero, (1, *zero[1:]), (1,) * slices, join)
    if width == 1 and slices == 2:
        operands = tuple(product(range(2), repeat=slices))
        for a, b, op, join in product(operands, operands, product(range(8), repeat=slices), range(4)):
            await check(a, b, op, join)
    else:
        rng = Random(0x4E45585553)
        for _ in range(2000):
            a = tuple(rng.randrange(mask + 1) for _ in range(slices))
            b = tuple(rng.randrange(mask + 1) for _ in range(slices))
            op = tuple(rng.randrange(8) for _ in range(slices))
            await check(a, b, op, rng.randrange(1 << slices))
