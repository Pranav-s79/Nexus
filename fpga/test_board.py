import serial
from struct import unpack
from fpga.frames import frame, decode, encode_batch

PORT = "COM6"
BAUD = 115200

def main() -> None:
    with serial.Serial(PORT, BAUD, timeout=2, write_timeout=2) as board:
        verify(board)


def verify(board: serial.Serial) -> None:
    def transfer(packet: bytes) -> bytes:
        command, sequence = packet[3:5]
        if board.write(packet) != len(packet):
            raise IOError("Incomplete UART write")
        response = board.read(18)
        if len(response) != 18:
            raise TimeoutError(
                f"{board.port} command {command} sequence {sequence}: "
                f"received {len(response)}/18 bytes ({response.hex()}). "
                "Check the programmed image and restart from RESET."
            )
        return decode(response, command, sequence)

    def exchange(command: int, sequence: int, payload: bytes = b"") -> bytes:
        return transfer(frame(command, sequence, payload))

    board.reset_input_buffer()

    # RESET: Clear hardware state
    response = exchange(0, 0)
    build_id = unpack("<I", response[:4])[0]
    print("Build ID:", build_id)

    # LOAD: Prepare one MAC operation
    workload = {
        "schema_version": 1,
        "signedness": "unsigned",
        "operations": [
            {
                "op": "mac",
                "thread": 0,
                "acc": 0,
                "tag": 1,
                "a": 19,
                "b": 35
            }
        ]
    }

    response = transfer(encode_batch(workload)[0])
    assert response[0] == 1
    print("Loaded operations:", response[0])

    # RUN: Execute on FPGA
    response = exchange(2, 2)
    cycles, completed = unpack("<IB", response[:5])

    # GET: Retrieve hardware result
    response = exchange(3, 3, bytes([0]))
    result, tag, context, flags = unpack("<IHBB", response[:8])

    print("Result:", result)
    print("Cycles:", cycles)
    print("Completed:", completed)
    print("Tag:", tag)
    print("Context:", context)
    print("Wide mode:", bool(flags & 2))
    print("Hardware error:", bool(flags & 1))

    assert result == 665
    assert (cycles, completed) == (2, 1)
    assert tag == 1 and context == 0
    assert flags & 2
    assert not (flags & 1)

    def batch(name: str, pairs: list[tuple[int, int]], expected: list[int]) -> None:
        exchange(4, 0)
        operations = [
            dict(op="mac", thread=0, acc=i, tag=i+10, a=a, b=b)
            for i, (a, b) in enumerate(pairs)
        ]
        packets = encode_batch(dict(schema_version=1, signedness="unsigned", operations=operations))
        for index, packet in enumerate(packets, 1):
            loaded = transfer(packet)
            assert loaded[0] == index
        elapsed, count = unpack("<IB", exchange(2, 20)[:5])
        assert (elapsed, count) == (2, len(pairs)), (name, elapsed, count)
        values: list[int] = []
        for i, (a, b) in enumerate(pairs):
            reply = exchange(3, 21+i, bytes([i]))
            value, label, ctx, status = unpack("<IHBB", reply[:8])
            assert (label, ctx, status) == (10+i, i, 2 if max(a, b) > 15 else 0)
            values.append(value)
        assert values == expected, (name, values, expected)
        print(f"{name}: {values}, {count} completed in {elapsed} cycles")

    exchange(0, 0)
    batch("Parallel INT4", [(15, 15), (8, 7), (3, 5), (0, 12)], [225, 56, 15, 0])
    batch("Persistence after NEXT", [(2, 3)], [225 + 6])
    exchange(0, 0)
    batch("INT8 after RESET", [(255, 255)], [65025])
    print("HARDWARE TEST PASSED")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O to enable hardware checks")
    main()
