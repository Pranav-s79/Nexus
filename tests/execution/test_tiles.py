import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def exhaustive(dut) -> None:
    for bits in (4, 8):
        dut.wide.value = int(bits == 8)
        for signed in (0, 1):
            dut.signs.value = signed * 15
            low = -signed * (1 << (bits - 1))
            values = range(low, low + (1 << bits))
            for a in values:
                dut.a.value = (a & 15) * 0x1111
                dut.high_a.value = (a >> 4) & 15
                for b in values:
                    dut.b.value = (b & 15) * 0x1111
                    dut.high_b.value = (b >> 4) & 15
                    await Timer(1, unit="ns")
                    expected = (a * b) & 0xffffffff
                    if bits == 4:
                        expected *= sum(1 << (32 * i) for i in range(4))
                    assert int(dut.products.value) == expected, (bits, signed, a, b)
