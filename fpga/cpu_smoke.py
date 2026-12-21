"""Eight-thread CPU board check. Overwrites the first 192 instruction and 32 data bytes."""
import argparse
from collections.abc import Generator
from struct import pack, unpack

from fpga.frames import decode, frame


def run_program() -> Generator[bytes, bytes, tuple[int, int]]:
    """Yield UART frames and accept raw responses so simulation uses the same host."""
    sequence = 0

    def transfer(command: int, payload: bytes = b"") -> Generator[bytes, bytes, bytes]:
        nonlocal sequence
        sequence += 1
        reply = yield frame(command, sequence, payload)
        data = decode(reply, command, sequence)
        used = {0x13: 4, 0x16: 11, 0x17: 8}.get(command, 0)
        if any(data[used:]):
            raise ValueError(f"Nonzero reserved bytes in reply {sequence}")
        return data[:used]

    yield from transfer(0x10)
    for thread in range(8):
        pc = thread * 24
        address = thread * 4
        # Each program reads its own word, adds 5, doubles it and writes it back.
        program = (
            (address << 20) | 0x093,  # addi x1,x0,address
            0x0000A103,               # lw x2,0(x1)
            0x00510193,               # addi x3,x2,5
            0x00318233,               # add x4,x3,x3
            0x0040A023,               # sw x4,0(x1)
            0x00100073,               # ebreak
        )
        for offset, word in enumerate(program):
            yield from transfer(0x11, pack("<II", pc + 4 * offset, word))
        yield from transfer(0x12, pack("<II", address, thread + 1))
        yield from transfer(0x14, pack("<BI", thread, pc))

    yield from transfer(0x15, bytes([255]))
    for _ in range(64):
        status = yield from transfer(0x16)
        running, active, fault, cycles = unpack("<BBBQ", status)
        if fault or running > 1 or bool(active) != bool(running):
            raise ValueError(f"Unexpected CPU status {status.hex()}")
        if not running:
            break
    else:
        raise TimeoutError("CPU remained active for 64 status polls")
    retired = int.from_bytes((yield from transfer(0x17)), "little")
    if cycles == 0 or retired != 40:
        raise ValueError(f"Invalid counters: {cycles=} {retired=}")
    for thread in range(8):
        result = yield from transfer(0x13, pack("<I", thread * 4))
        value = int.from_bytes(result, "little")
        if value != 2 * (thread + 6):
            raise ValueError(f"Thread {thread} wrote {value}, expected {2 * (thread + 6)}")
    return cycles, retired


def main() -> None:
    import serial

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", help="Serial port of the programmed Basys 3 CPU lab")
    args = parser.parse_args()
    test = run_program()
    packet = next(test)
    with serial.Serial(args.port, 115200, timeout=2, write_timeout=2) as board:
        while True:
            if board.write(packet) != len(packet):
                raise OSError("Incomplete UART write")
            reply = board.read(18)
            try:
                packet = test.send(reply)
            except StopIteration as completed:
                cycles, retired = completed.value
                print(f"PASS: {retired} retired in {cycles} cycles ({retired/cycles:.4f} IPC)")
                return


if __name__ == "__main__":
    main()
