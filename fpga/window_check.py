"""Board check of the CPU's MAC window and display: aliased addresses fault, sums wrap at 32 bits.

    python -m fpga.window_check COM6
"""
import sys
from collections.abc import Callable
from struct import pack, unpack

from benchmarks.cpu_dot import branch, i_type, store
from fpga.frames import decode, frame

STOP = 0x00100073
Send = Callable[..., bytes]


def run(send: Send, code: list[int]) -> tuple[int, int]:
    """Run code on thread 0; return (fault mask, cycles)."""
    send(0x10)
    for i, word in enumerate(code):
        send(0x11, pack("<II", 4 * i, word))
    send(0x14, pack("<BI", 0, 0))
    send(0x15, b"\1")
    for _ in range(3000):
        running, _, fault, cycles = unpack("<BBBQ", send(0x16)[:11])
        if not running:
            return fault, cycles
    raise TimeoutError("CPU still running")


def check(send: Send) -> None:
    accesses = ([store(0, 30, offset) for offset in (0, 4, 8, 32)] +
                [i_type(3, 30, offset, 2, 3) for offset in (16, 20, 24, 28)])
    for base in [0x4000] + [0x4000 | 1 << bit for bit in range(15, 32)]:
        for word in accesses:
            fault, _ = run(send, [base | 0xF37, word, STOP])    # lui x30
            if fault != (base != 0x4000):
                raise ValueError(f"Base {base:#x}, instruction {word:#x}: fault mask {fault}")
    print(f"{len(accesses)} legal accesses pass, {17 * len(accesses)} aliased accesses fault")

    # Each step adds (-128)**2 = 2**14 to all four accumulators.
    for steps in (131071, 131072, 262145):
        code = [0x808082B7, i_type(5, 5, 0x080),                # x5 = 0x80808080
                (steps + 2048) >> 12 << 12 | 0x337, i_type(6, 6, steps),
                0x47B7, store(5, 15, 0),                        # x15 = window, DOT_A
                store(5, 15, 4), i_type(6, 6, -1), branch(1, 6, 0, -8)]
        for lane in range(4):
            code += [i_type(7, 15, 16 + 4 * lane, 2, 3), store(7, 0, 4 * lane)]
        fault, cycles = run(send, code + [STOP])
        got = [int.from_bytes(send(0x13, pack("<I", 4 * i))[:4], "little") for i in range(4)]
        want = steps << 14 & 0xFFFFFFFF
        if fault or got != [want] * 4:
            raise ValueError(f"{steps} steps: fault {fault}, got {got}, expected {want}")
        print(f"{steps} steps: every accumulator {want:#010x}, {cycles} cycles")


def main(port: str) -> None:
    import serial  # only the board run needs pyserial

    with serial.Serial(port, 115200, timeout=1) as link:
        link.reset_input_buffer()
        sequence = 0

        def send(command: int, payload: bytes = b"") -> bytes:
            nonlocal sequence
            sequence = (sequence + 1) & 255
            link.write(frame(command, sequence, payload))
            return decode(link.read(18), command, sequence)

        check(send)


if __name__ == "__main__":
    main(sys.argv[1])
