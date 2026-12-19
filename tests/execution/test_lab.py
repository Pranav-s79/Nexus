import os
from functools import reduce
from operator import xor
from struct import pack

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, with_timeout


@cocotb.test()
async def serial_replay(dut) -> None:
    div = int(os.environ["DIV"])
    dut.rx.value = 1
    dut.reset.value = 1
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await ClockCycles(dut.clk, 5)
    dut.reset.value = 0

    async def command(op: int, payload: bytes = b"", corrupt: bool = False) -> bytes:
        packet = bytes([165,1,12,op,42]) + payload.ljust(12,b"\0")
        for byte_index, byte in enumerate(packet + bytes([reduce(xor,packet) ^ corrupt])):
            for bit in range(10):
                dut.rx.value = ((byte*2+512) >> bit) & 1
                clocks = div // 2 if byte_index == 17 and bit == 9 else div
                await ClockCycles(dut.clk, clocks)
        if corrupt:
            await ClockCycles(dut.clk,25*div)
            assert dut.tx.value == 1
            return b""
        data = bytearray()
        for _ in range(18):
            await with_timeout(FallingEdge(dut.tx), 3*div*10, "ns")
            await ClockCycles(dut.clk,div+div//2)
            value = 0
            for i in range(8):
                value |= int(dut.tx.value) << i
                await ClockCycles(dut.clk,div)
            assert dut.tx.value == 1
            data.append(value)
        assert reduce(xor,data) == 0 and data[:5] == packet[:5], data
        return bytes(data[5:17])

    assert int.from_bytes(await command(0),"little") == 1
    await command(1,corrupt=True)
    for i,(a,b) in enumerate([(4,8),(2,2),(3,1),(1,3),(19,35),(1,1)]):
        response = await command(1,pack("<IIBBH",a,b,i%5,0,i))
        assert response[0] == i+1
    assert (await command(2))[:5] == pack("<IB",4,6)
    for i,value in enumerate([32,4,3,3,665,33]):
        assert (await command(3,bytes([i])))[:8] == pack("<IHBB",value,i,i%5,2*(i==4))
    await command(4)
    await command(1,pack("<IIBBH",0,0,0,1,77))
    assert (await command(2))[:5] == pack("<IB",2,1)
    assert (await command(3))[:8] == pack("<IHBB",33,77,0,0)
