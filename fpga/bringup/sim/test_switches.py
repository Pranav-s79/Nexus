import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def test_all_switches(dut):

    for pattern in range(65536):

        dut.sw.value = pattern

        await Timer(10, unit="ns")

        actual = int(dut.led.value)

        assert actual == pattern, (
            f"Expected {pattern:04X}, got {actual:04X}"
        )

    dut._log.info("PASS: All 65,536 patterns verified")