"""INT8 dot products on the NEXUS CPU: shift-and-add software, then the MAC window.

Both versions use the same operands and must return the same sums. The MAC
version needs the CPU image from research/cpu-mac. See docs/INTEGRATION.md.

    python -m benchmarks.cpu_dot COM6
"""
import sys
from collections.abc import Generator
from random import Random
from struct import pack, unpack

from fpga.frames import decode, frame

N = 64                          # elements per thread
A, B, OUT = 0, 512, 1024        # data RAM byte addresses
COMMON = 8 * 12                 # shared code starts after eight 3-word prologues


def i_type(rd: int, rs1: int, value: int, fn: int = 0, op: int = 0x13) -> int:
    return (value & 4095) << 20 | rs1 << 15 | fn << 12 | rd << 7 | op


def add(rd: int, rs1: int, rs2: int, sub: bool = False) -> int:
    return sub << 30 | rs2 << 20 | rs1 << 15 | rd << 7 | 0x33


def store(src: int, base: int, offset: int, fn: int = 2) -> int:
    return ((offset & 0xFE0) << 20 | src << 20 | base << 15 |
            fn << 12 | (offset & 31) << 7 | 0x23)


def branch(fn: int, a: int, b: int, delta: int) -> int:
    return ((delta & 4096) << 19 | (delta & 2016) << 20 | b << 20 | a << 15 |
            fn << 12 | (delta & 30) << 7 | (delta & 2048) >> 4 | 0x63)


def jump(delta: int) -> int:
    return ((delta & 0x100000) << 11 | (delta & 0x7FE) << 20 |
            (delta & 0x800) << 9 | (delta & 0xFF000) | 0x6F)


def program(use_mac: bool, lanes: bool = False) -> list[int]:
    """x10=&a, x11=&b, x12=sum, x13=count. lanes stores each accumulator instead of the sum."""
    words = []
    for t in range(8):
        words += [i_type(10, 0, t * N), i_type(14, 0, t * 4),
                  jump(COMMON - (t * 12 + 8))]
    if use_mac:
        words += [
            i_type(11, 10, B), i_type(12, 0, 0), i_type(13, 0, N // 4),
            0x47B7,                             # lui x15, 4: the MAC window
            i_type(5, 10, 0, 2, 0x03),          # loop: lw x5, 0(x10)
            i_type(6, 11, 0, 2, 0x03),          # lw x6, 0(x11)
            store(5, 15, 0),                    # DOT_A
            store(6, 15, 4),                    # DOT_B: four multiply-accumulates
            i_type(10, 10, 4), i_type(11, 11, 4), i_type(13, 13, -1),
            branch(1, 13, 0, -28),              # bne x13, x0, loop
        ]
        for lane in range(4):
            words += [i_type(7, 15, 16 + 4 * lane, 2, 0x03),
                      store(7, 14, OUT + 32 * lane) if lanes else add(12, 12, 7)]
        if lanes:
            return words + [0x00100073]
        return words + [store(12, 14, OUT), 0x00100073]
    # Software: x5*x6 -> x7 by shift-and-add.
    words += [
        i_type(11, 10, B), i_type(12, 0, 0), i_type(13, 0, N),
        i_type(5, 10, 0, 0, 0x03),          # loop: lb x5, 0(x10)
        i_type(6, 11, 0, 0, 0x03),          # lb x6, 0(x11)
        i_type(7, 0, 0),
        branch(5, 6, 0, 12),                # bge x6, x0, mul
        add(5, 0, 5, sub=True),             # make the multiplier non-negative
        add(6, 0, 6, sub=True),
        branch(0, 6, 0, 28),                # mul: beq x6, x0, done
        i_type(28, 6, 1, 7),                # andi x28, x6, 1
        branch(0, 28, 0, 8),                # beq x28, x0, skip
        add(7, 7, 5),
        i_type(5, 5, 1, 1),                 # skip: slli x5, x5, 1
        i_type(6, 6, 1, 5),                 # srli x6, x6, 1
        jump(-24),                          # j mul
        add(12, 12, 7),                     # done:
        i_type(10, 10, 1), i_type(11, 11, 1), i_type(13, 13, -1),
        branch(1, 13, 0, -68),              # bne x13, x0, loop
        store(12, 14, OUT),
        0x00100073,                         # ebreak
    ]
    return words


def vectors(seed: int = 0xD07) -> tuple[list[int], list[int]]:
    rng = Random(seed)
    return ([rng.randrange(-128, 128) for _ in range(8 * N)],
            [rng.randrange(-128, 128) for _ in range(8 * N)])


def run_program(use_mac: bool, lanes: bool = False) -> Generator[bytes, bytes, tuple[int, int]]:
    """Yield UART frames and accept raw replies; returns (cycles, retired)."""
    sequence = 0

    def transfer(command: int, payload: bytes = b"") -> Generator[bytes, bytes, bytes]:
        nonlocal sequence
        sequence = (sequence + 1) & 255
        reply = yield frame(command, sequence, payload)
        return decode(reply, command, sequence)

    yield from transfer(0x10)
    for i, word in enumerate(program(use_mac, lanes)):
        yield from transfer(0x11, pack("<II", 4 * i, word))
    a, b = vectors()
    for base, values in ((A, a), (B, b)):
        raw = pack(f"<{len(values)}b", *values)
        for offset in range(0, len(raw), 4):
            yield from transfer(0x12, pack("<I", base + offset) + raw[offset:offset + 4])
    # Data RAM survives a reset, so overwrite sums left by an earlier run.
    for offset in range(0, 128, 4):
        yield from transfer(0x12, pack("<II", OUT + offset, 0xDEADBEEF))
    for thread in range(8):
        yield from transfer(0x14, pack("<BI", thread, thread * 12))
    yield from transfer(0x15, bytes([255]))
    for _ in range(256):
        running, _, fault, cycles = unpack("<BBBQ", (yield from transfer(0x16))[:11])
        if fault:
            raise ValueError(f"CPU fault mask {fault:#x}")
        if not running:
            break
    else:
        raise TimeoutError("CPU still running")
    retired = int.from_bytes((yield from transfer(0x17))[:8], "little")
    step = 4 if lanes else 1
    for i in range(8 * step):
        lane, t = divmod(i, 8)
        got = int.from_bytes((yield from transfer(0x13, pack("<I", OUT + 4 * i)))[:4], "little")
        pick = slice(t * N + lane, (t + 1) * N, step)
        want = sum(x * y for x, y in zip(a[pick], b[pick])) & 0xFFFFFFFF
        if got != want:
            raise ValueError(f"Thread {t} lane {lane}: got {got:#x}, expected {want:#x}")
    return cycles, retired


def report(cycles: int, retired: int) -> str:
    macs = 8 * N
    return (f"{macs} MACs correct, {cycles} cycles, {retired} instructions, "
            f"{cycles / macs:.1f} cycles/MAC, IPC {retired / cycles:.2f}")


def main(port: str) -> None:
    import serial  # only the board run needs pyserial

    with serial.Serial(port, 115200, timeout=1) as link:
        link.reset_input_buffer()
        for name, use_mac, lanes in (("Software", False, False), ("MAC", True, False),
                                     ("MAC, each accumulator checked", True, True)):
            host = run_program(use_mac, lanes)
            packet = next(host)
            while True:
                link.write(packet)
                try:
                    packet = host.send(link.read(18))
                except StopIteration as done:
                    print(f"{name}:", report(*done.value))
                    break


if __name__ == "__main__":
    main(sys.argv[1])
