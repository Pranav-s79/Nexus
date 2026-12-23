"""Classify MNIST digits on the NEXUS CPU, with the MAC window or in software.

Every hidden value, score and answer must equal models/digits.py.

    python -m benchmarks.digits COM6 --images 200
"""
import argparse
import time
from collections.abc import Callable
from struct import pack, unpack
from typing import Any

import numpy as np

from benchmarks.cpu_dot import add, branch, i_type, jump, store
from fpga.frames import decode, frame
from models.digits import DIGITS, HIDDEN, PIXELS, Model, infer, load

# Data RAM byte addresses. The MAC loop reads 28 bytes at a time, so layer 2 rows are
# zero padded from 32 to 56 bytes; layer 1 rows (196 bytes) already fit.
ROW2 = 56
IMAGE = 0
W1 = 256
W2 = W1 + HIDDEN * PIXELS
B1 = W2 + DIGITS * ROW2
B2 = B1 + 4 * HIDDEN
HID = B2 + 4 * DIGITS           # 56 bytes, the last 24 stay zero
SCORES = HID + ROW2
FLAGS1 = SCORES + 4 * DIGITS    # one word per thread: finished layer 1
FLAGS2 = FLAGS1 + 32            # finished layer 2
ANSWER = FLAGS2 + 32
END = ANSWER + 4
EBREAK = 0x00100073

Item = int | str | Callable[[int, dict[str, int]], int]


def assemble(items: list[Item]) -> list[int]:
    """A string names the next instruction. A function gets its own address and all labels."""
    labels: dict[str, int] = {}
    code: list[int | Callable[[int, dict[str, int]], int]] = []
    for item in items:
        if isinstance(item, str):
            assert item not in labels, item
            labels[item] = 4 * len(code)
        else:
            code.append(item)
    return [word if isinstance(word, int) else word(4 * i, labels) for i, word in enumerate(code)]


def li(rd: int, value: int) -> list[Item]:
    if -2048 <= value < 2048:
        return [i_type(rd, 0, value)]
    return [(value + 2048) >> 12 << 12 | rd << 7 | 0x37, i_type(rd, rd, value)]


def br(fn: int, a: int, b: int, label: str) -> Item:
    return lambda pc, at: branch(fn, a, b, at[label] - pc)


def go(label: str, link: int = 0) -> Item:
    return lambda pc, at: jump(at[label] - pc) | link << 7


def lw(rd: int, base: int, offset: int = 0) -> int:
    return i_type(rd, base, offset, 2, 0x03)


BEQ, BNE, BLT, BGE = 0, 1, 4, 5


def layer(name: str, rows: int, source: int, length: int, stride: int, bias: int,
          finish: list[Item]) -> list[Item]:
    """Thread x31 computes rows x31, x31+8, ... x21 points at the row's weights."""
    return [
        i_type(20, 31, 0), name,
        i_type(5, 0, rows), br(BGE, 20, 5, name + "_done"),
        *li(10, source), *li(13, source + length), i_type(11, 21, 0), go("dot", link=1),
        i_type(5, 20, 2, 1), *li(6, bias), add(5, 5, 6), lw(7, 5), add(12, 12, 7),
        *finish,
        i_type(21, 21, 8 * stride), i_type(20, 20, 8), go(name), name + "_done",
    ]


def barrier(name: str, flags: int, wait: list[Item]) -> list[Item]:
    """Raise this thread's flag, then wait for all eight. wait runs in between."""
    code: list[Item] = [*li(9, flags), i_type(5, 31, 2, 1), add(5, 5, 9),
                        i_type(6, 0, 1), store(6, 5, 0), *wait]
    for t in range(8):
        code += [f"{name}{t}", lw(5, 9, 4 * t), br(BEQ, 5, 0, f"{name}{t}")]
    return code


def program(shift: int, use_mac: bool) -> tuple[list[int], list[int]]:
    """Return the instructions and the eight thread start addresses."""
    items: list[Item] = []
    starts = []
    for t in range(8):
        starts.append(4 * len(items))
        items += [i_type(31, 0, t), *li(21, W1 + PIXELS * t), *li(22, W2 + ROW2 * t), go("main")]
    items += [
        "main", 0x47B7,                                     # lui x15, 4: the MAC window
        # Layer 1: shift down, then clamp to 0..127. The lower limit is the ReLU.
        *layer("one", HIDDEN, IMAGE, PIXELS, PIXELS, B1, [
            i_type(12, 12, 0x400 | shift, 5),               # srai
            br(BGE, 12, 0, "positive"), i_type(12, 0, 0), "positive",
            i_type(6, 0, 127), br(BGE, 6, 12, "small"), i_type(12, 6, 0), "small",
            *li(5, HID), add(5, 5, 20), store(12, 5, 0, 0)]),       # sb
        # Layer 2 needs every hidden value, so all threads meet here first.
        *barrier("meet", FLAGS1, []),
        i_type(21, 22, 0),
        *layer("two", DIGITS, HID, ROW2 if use_mac else HIDDEN, ROW2, B2, [
            i_type(5, 20, 2, 1), *li(6, SCORES), add(5, 5, 6), store(12, 5, 0)]),
        # Thread 0 waits for the others, picks the largest score and clears the flags.
        *barrier("last", FLAGS2, [br(BEQ, 31, 0, "last0"), EBREAK]),
        *li(10, SCORES), lw(12, 10), i_type(13, 0, 0), i_type(20, 0, 1),
        "pick", i_type(10, 10, 4), lw(5, 10), br(BGE, 12, 5, "keep"),
        i_type(12, 5, 0), i_type(13, 20, 0), "keep",
        i_type(20, 20, 1), i_type(6, 0, DIGITS), br(BNE, 20, 6, "pick"),
        *li(5, ANSWER), store(13, 5, 0), store(13, 15, 32),     # 0x4020: the board display
        *li(9, FLAGS1), *(store(0, 9, 4 * i) for i in range(16)), EBREAK,
        # x12 = sum of x10[i] * x11[i] while x10 < x13. x1 holds the return address.
        "dot",
    ]
    if use_mac:
        items += [store(0, 15, 8), "steps"]                 # clear the accumulators
        for i in range(7):
            items += [lw(5, 10, 4 * i), lw(6, 11, 4 * i), store(5, 15, 0), store(6, 15, 4)]
        items += [i_type(10, 10, 28), i_type(11, 11, 28), br(BNE, 10, 13, "steps"),
                  lw(12, 15, 16), lw(5, 15, 20), lw(6, 15, 24), lw(7, 15, 28),
                  add(12, 12, 5), add(6, 6, 7), add(12, 12, 6)]
    else:
        # x10[i] is 0..127 and often zero: skip four zeros at once, then single zeros,
        # then shift and add its seven bits.
        items += [i_type(12, 0, 0), "steps", lw(6, 10), br(BEQ, 6, 0, "skip")]
        for i in range(4):
            items += [i_type(6, 10, i, 4, 0x03), br(BEQ, 6, 0, f"next{i}"),     # lbu
                      i_type(5, 11, i, 0, 0x03)]                                # lb
            for bit in range(7):
                items += [i_type(7, 6, 1 << bit, 7), br(BEQ, 7, 0, f"zero{i}{bit}"),
                          add(12, 12, 5), f"zero{i}{bit}"]
                if bit < 6:
                    items.append(i_type(5, 5, 1, 1))
            items.append(f"next{i}")
        items += ["skip", i_type(10, 10, 4), i_type(11, 11, 4), br(BNE, 10, 13, "steps")]
    items.append(i_type(0, 1, 0, 0, 0x67))                  # return
    code = assemble(items)
    assert len(code) <= 1024, len(code)
    return code, starts


def memory(model: Model) -> bytes:
    """Data RAM from W1 to END: weights and biases, everything else zero."""
    rows2 = np.zeros((DIGITS, ROW2), np.int8)
    rows2[:, :HIDDEN] = model.w2
    raw = (model.w1.tobytes() + rows2.tobytes() + model.b1.astype("<i4").tobytes() +
           model.b2.astype("<i4").tobytes())
    assert len(raw) == HID - W1
    return raw.ljust(END - W1, b"\0")


def check(model: Model, image: np.ndarray, hidden: bytes, scores: bytes, answer: int) -> None:
    want_hidden, want_scores = infer(model, image)
    if list(hidden) != want_hidden.tolist():
        raise ValueError(f"Hidden values {list(hidden)}, expected {want_hidden.tolist()}")
    if list(unpack("<10i", scores)) != want_scores.tolist() or answer != want_scores.argmax():
        raise ValueError(f"Scores {unpack('<10i', scores)}, answer {answer}; expected {want_scores}")


class Board:
    """The CPU lab with the digit program loaded. link needs write() and read()."""

    def __init__(self, link: Any, model: Model, use_mac: bool = True,
                 progress: Callable[[float], None] = lambda done: None) -> None:
        self.link, self.model, self.sequence = link, model, 0
        code, starts = program(model.shift, use_mac)
        weights = memory(model)
        self.send(0x10)
        for i, word in enumerate(code):
            self.send(0x11, pack("<II", 4 * i, word))
        for thread, pc in enumerate(starts):
            self.send(0x14, pack("<BI", thread, pc))
        for i in range(0, len(weights), 4):
            progress(i / len(weights))
            self.send(0x12, pack("<I", W1 + i) + weights[i:i + 4])

    def send(self, command: int, payload: bytes = b"") -> bytes:
        self.sequence = (self.sequence + 1) & 255
        self.link.write(frame(command, self.sequence, payload))
        reply = self.link.read(18)
        if not reply:
            raise TimeoutError("No answer. Is the board on with the CPU bitstream loaded?")
        return decode(reply, command, self.sequence)

    def read(self, address: int, size: int) -> bytes:
        return b"".join(self.send(0x13, pack("<I", address + i))[:4] for i in range(0, size, 4))

    def classify(self, image: np.ndarray) -> tuple[int, list[int], int]:
        """Return the digit, its ten scores and the cycle count. Raises if any value is wrong."""
        raw = image.tobytes()
        for i in range(0, PIXELS, 4):
            self.send(0x12, pack("<I", IMAGE + i) + raw[i:i + 4])
        self.send(0x12, pack("<II", ANSWER, 99))            # so an old answer cannot pass
        self.send(0x15, b"\xff")
        for _ in range(1000):
            running, _, fault, cycles = unpack("<BBBQ", self.send(0x16)[:11])
            if not running:
                break
        else:
            raise TimeoutError("CPU still running")
        if fault:
            raise ValueError(f"CPU fault mask {fault:#x}. Is the latest bitstream loaded?")
        answer = int.from_bytes(self.read(ANSWER, 4), "little")
        scores = self.read(SCORES, 4 * DIGITS)
        check(self.model, image, self.read(HID, HIDDEN), scores, answer)
        return answer, list(unpack("<10i", scores)), cycles


def main() -> None:
    import serial  # only the board run needs pyserial

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("port")
    parser.add_argument("--images", type=int, default=200, help="up to 1000")
    parser.add_argument("--software", action="store_true", help="multiply without the MAC")
    args = parser.parse_args()
    model, images, labels = load()
    images = images[:args.images]
    with serial.Serial(args.port, 115200, timeout=1) as link:
        link.reset_input_buffer()
        board = Board(link, model, not args.software)
        begin = time.perf_counter()
        results = [board.classify(image) for image in images]
        elapsed = time.perf_counter() - begin
        retired = int.from_bytes(board.send(0x17)[:8], "little")
    total = len(results)
    right = sum(answer == label for (answer, _, _), label in zip(results, labels))
    cycles = [count for _, _, count in results]
    mean = sum(cycles) / total
    print(f"{'Software' if args.software else 'MAC'}: {total} images, every hidden value, score and "
          f"answer equals the reference")
    print(f"  {right}/{total} digits correct ({right / total:.1%})")
    print(f"  {mean:,.0f} cycles per image (min {min(cycles):,}, max {max(cycles):,}), "
          f"{mean / 12500:.2f} ms at 12.5 MHz; last image {retired:,} instructions")
    print(f"  {1000 * elapsed / total:.0f} ms per image including the UART and read-back checks")


if __name__ == "__main__":
    main()
