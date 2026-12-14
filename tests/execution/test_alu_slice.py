from itertools import product
from random import Random

import cocotb
from cocotb.handle import HierarchyObject
from cocotb.triggers import Timer


def reference_model(
    width: int, opcode: int, a: int, b: int, carry_in: int
) -> tuple[int, int]:
    modulus = 1 << width

    if opcode == 0b000:
        total = a + b + carry_in
        return total % modulus, int(total >= modulus)
    if opcode == 0b001:
        difference = a - b - (1 - carry_in)
        return difference % modulus, int(difference >= 0)
    if opcode == 0b010:
        return a & b, 0
    if opcode == 0b011:
        return a | b, 0
    if opcode == 0b100:
        return a ^ b, 0
    return 0, 0


async def check_vector(
    dut: HierarchyObject, width: int, opcode: int, a: int, b: int, carry_in: int
) -> None:
    dut.a.value = a
    dut.b.value = b
    dut.opcode.value = opcode
    dut.carry_in.value = carry_in
    await Timer(1, unit="ns")

    expected_result, expected_carry = reference_model(width, opcode, a, b, carry_in)
    actual_result = int(dut.result.value)
    actual_carry = int(dut.carry_out.value)
    assert (actual_result, actual_carry) == (expected_result, expected_carry), (
        f"width={width}, opcode={opcode:03b}, a={a:#x}, b={b:#x}, carry_in={carry_in}: "
        f"expected result={expected_result:#x}, carry_out={expected_carry}; "
        f"actual result={actual_result:#x}, carry_out={actual_carry}"
    )


@cocotb.test()
async def test_alu_slice(dut: HierarchyObject) -> None:
    width = len(dut.a)
    modulus = 1 << width
    opcodes = list(range(8))

    if width <= 4:
        for a, b, carry_in, opcode in product(range(modulus), range(modulus), (0, 1), opcodes):
            await check_vector(dut, width, opcode, a, b, carry_in)
        dut._log.info("WIDTH=%d: %d exhaustive vectors passed", width, 16 * modulus**2)
        return

    maximum = modulus - 1
    alternating = sum(1 << bit for bit in range(0, width, 2))
    operands = sorted({0, 1, maximum - 1, maximum, alternating, maximum ^ alternating})
    for a, b, carry_in, opcode in product(operands, operands, (0, 1), opcodes):
        await check_vector(dut, width, opcode, a, b, carry_in)

    rng = Random(0x4E45585553)
    random_vectors_per_opcode = 1024
    for _ in range(random_vectors_per_opcode):
        rng.shuffle(opcodes)
        for opcode in opcodes:
            a = rng.randrange(modulus)
            b = rng.randrange(modulus)
            carry_in = rng.randrange(2)
            await check_vector(dut, width, opcode, a, b, carry_in)

    dut._log.info(
        "WIDTH=%d: %d directed vectors and %d randomized vectors per opcode passed",
        width,
        2 * len(opcodes) * len(operands)**2,
        random_vectors_per_opcode,
    )
