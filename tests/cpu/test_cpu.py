from random import Random

import cocotb
import numpy as np
from cocotb.handle import HierarchyObject
from cocotb.triggers import Timer

from benchmarks import digits
from models.digits import Model, infer, load

STOP = 0x00100073
MASK = 0xFFFFFFFF


def imm(rd: int, rs1: int, value: int, fn: int = 0, op: int = 0x13) -> int:
    return (value & 4095) << 20 | rs1 << 15 | fn << 12 | rd << 7 | op


def store(src: int, base: int, offset: int, fn: int = 2) -> int:
    return ((offset & 0xFE0) << 20 | src << 20 | base << 15 |
            fn << 12 | (offset & 31) << 7 | 0x23)


def branch(fn: int, a: int, b: int, delta: int) -> int:
    return ((delta & 4096) << 19 | (delta & 2016) << 20 | b << 20 | a << 15 |
            fn << 12 | (delta & 30) << 7 | (delta & 2048) >> 4 | 0x63)


def signed(x: int) -> int:
    return (x ^ (1 << 31)) - (1 << 31)


class Core:
    def __init__(self, dut: HierarchyObject) -> None:
        self.dut = dut

    async def tick(self) -> None:
        self.dut.clk.value = 0
        await Timer(5, unit="ns")
        self.dut.clk.value = 1
        await Timer(5, unit="ns")

    async def reset(self) -> None:
        d = self.dut
        d.start.value = d.host_en.value = d.host_write.value = 0
        d.start_mask.value = d.start_pcs.value = 0
        d.host_imem.value = d.host_addr.value = d.host_wdata.value = 0
        d.reset.value = 1
        await self.tick()
        d.reset.value = 0
        for port in (d.active, d.running, d.fault, d.retired, d.cycles):
            assert int(port.value) == 0

    async def program(self, pc: int, code: list[int]) -> None:
        for i, word in enumerate(code):
            await self.host(pc + 4 * i, word, instruction=True)

    async def host(self, address: int, value: int | None = None,
                   instruction: bool = False) -> int:
        d = self.dut
        assert address % 4 == 0 and 0 <= address < (4096 if instruction else 16384)
        d.host_en.value = 1
        d.host_imem.value = instruction
        d.host_write.value = value is not None
        d.host_addr.value = address // 4
        d.host_wdata.value = 0 if value is None else value
        await self.tick()
        d.host_en.value = 0
        return int(d.host_rdata.value) if value is None else 0

    async def launch(self, pcs: dict[int, int]) -> None:
        d = self.dut
        d.start_mask.value = sum(1 << t for t in pcs)
        d.start_pcs.value = sum(pc << (t * 32) for t, pc in pcs.items())
        d.start.value = 1
        await self.tick()
        d.start.value = 0
        assert int(d.cycles.value) == int(d.retired.value) == 0
        assert bool(d.running.value) == bool(d.active.value)

    async def run(self, pcs: dict[int, int], retired: int, faults: int = 0) -> None:
        d = self.dut
        await self.launch(pcs)
        active = sum(1 << t for t in pcs)
        count = elapsed = 0
        while int(d.running.value):
            assert int(d.active.value) & ~active == 0
            active = int(d.active.value)
            assert active and elapsed < 200 + 12 * retired, (active, count, elapsed)
            await self.tick()
            elapsed += 1
            assert int(d.cycles.value) == elapsed
            assert count <= int(d.retired.value) <= retired
            count = int(d.retired.value)
        assert int(d.active.value) == 0
        assert int(d.fault.value) == faults
        assert int(d.retired.value) == retired
        await self.tick()
        assert int(d.cycles.value) == elapsed
        assert int(d.retired.value) == retired


@cocotb.test()
async def threaded_arithmetic(dut: HierarchyObject) -> None:
    cpu = Core(dut)
    await cpu.reset()
    rng = Random(0xC0DE)
    pcs = {t: 512 * t for t in range(8)}
    await cpu.run({}, 0)
    for batch in range(5):
        results: dict[int, int] = {}
        count = 0
        for thread, pc in pcs.items():
            base = 256 * thread
            a, b = (rng.getrandbits(32), rng.getrandbits(32)) if batch else (
                [0, 127, 128, MASK, 0x80000000, 0x7FFFFFFF, 0xFFFF8000, 0x7FFFFF][thread],
                [0, 1, 31, MASK, 15, 1, 32, 33][thread])
            await cpu.host(base, a)
            await cpu.host(base + 4, b)
            code = [imm(31, 0, base), imm(1, 31, 0, 2, 3), imm(2, 31, 4, 2, 3),
                    imm(0, 0, -1), store(0, 31, 8)]
            results[base + 8] = 0
            offset = 12
            for immediate in (False, True):
                k = rng.randrange(-2048, 2048)
                v = (k & MASK) if immediate else b
                shift = v & 31
                expected = [a + v, a << shift, int(signed(a) < signed(v)), int(a < v),
                            a ^ v, a >> shift, a | v, a & v, signed(a) >> shift]
                if not immediate:
                    expected.append(a - v)
                for index, answer in enumerate(expected):
                    fn = (index if index < 8 else 5 if index == 8 else 0)
                    operand = (shift if fn in (1, 5) else k) if immediate else 2
                    word = imm(3, 1, operand, fn, 0x13 if immediate else 0x33)
                    code.extend([word | ((index >= 8) << 30), store(3, 31, offset)])
                    results[base + offset] = answer & MASK
                    offset += 4
            count += len(code)
            await cpu.program(pc, code + [STOP])
        await cpu.run(pcs, count)
        for addr, result in results.items():
            assert await cpu.host(addr) == result, (batch, addr, result)


@cocotb.test()
async def subwords(dut: HierarchyObject) -> None:
    cpu = Core(dut)
    await cpu.reset()
    data = bytearray.fromhex("12 80 ff a5")
    await cpu.host(16380, int.from_bytes(data, "little"))
    code = [0x40B7]  # LUI x1,4 sets x1 to one byte past the end of data RAM.
    expected: list[int] = []
    for fn in (0, 1, 2, 4, 5):
        size = 1 << (fn & 3)
        for lane in range(0, 4, size):
            code.extend([imm(2, 1, lane - 4, fn, 3), store(2, 0, len(expected) * 4)])
            expected.append(int.from_bytes(data[lane:lane + size], "little", signed=fn < 4) & MASK)
    for fn in (0, 1):
        size = 1 << fn
        for lane in range(0, 4, size):
            value = -117 + 7 * lane
            code.extend([imm(2, 0, value), store(2, 1, lane - 4, fn),
                         imm(3, 1, -4, 2, 3), store(3, 0, len(expected) * 4)])
            data[lane:lane + size] = value.to_bytes(size, "little", signed=True)
            expected.append(int.from_bytes(data, "little"))
    await cpu.program(0, code + [STOP])
    await cpu.run({7: 0}, len(code))
    for i, value in enumerate(expected):
        assert await cpu.host(4 * i) == value, i


@cocotb.test()
async def control_flow(dut: HierarchyObject) -> None:
    cpu = Core(dut)
    await cpu.reset()
    # Exercise both outcomes for each comparison. A bad decision
    # either executes an illegal instruction or skips a counted instruction.
    code = [imm(1, 0, -1), imm(2, 0, 1)]
    taken = 0
    for fn in (0, 1, 4, 5, 6, 7):
        for a, b, taken_fns in ((1, 1, (0, 5, 7)), (1, 2, (1, 4, 7)), (2, 1, (1, 5, 6))):
            jump = fn in taken_fns
            code += [branch(fn, a, b, 8), 0 if jump else imm(0, 0, 1)]
            taken += jump
    code += [branch(1, 0, 0, 2), imm(3, 0, 3), imm(3, 3, -1), branch(1, 3, 0, -4)]
    pc = 256 + 4 * len(code)
    code += [0x008000EF, 0, store(1, 0, 0), 0x00001117, store(2, 0, 4),
             imm(3, 0, pc + 33), imm(3, 3, 0, 0, 0x67), 0, store(3, 0, 8)]
    await cpu.program(256, code + [STOP])
    await cpu.run({2: 256}, len(code) - taken + 4 - 2)
    assert await cpu.host(0) == pc + 4
    assert await cpu.host(4) == pc + 12 + 4096
    assert await cpu.host(8) == pc + 28


@cocotb.test()
async def isolate_faults(dut: HierarchyObject) -> None:
    cpu = Core(dut)
    await cpu.reset()
    await cpu.host(0, 0xF00DFACE)
    await cpu.program(0, [imm(1, 0, 59), store(1, 0, 4), STOP])
    await cpu.program(4092, [imm(0, 0, 0)])
    await cpu.run({0: 0, 1: 2, 3: 4096, 5: 0xFFFFFFFC, 7: 4092}, 3, 0xAA)
    bad = [0xFFFFFFFF, 0x73, imm(3, 0, 2, 2, 3), imm(3, 0, 1, 1, 3),
           imm(3, 0, 0, 3, 3), imm(3, 0, -1, 4, 3), store(0, 0, 1),
           store(0, 0, 3, 1), store(0, 0, 0, 3), store(0, 0, -4),
           branch(0, 0, 0, 2), branch(2, 0, 0, 4), 0x002001EF,
           imm(3, 0, -4, 0, 0x67), imm(3, 0, 2, 0, 0x67), 0x02000033]
    for word in bad:
        await cpu.program(128, [imm(3, 0, 71), word, store(0, 0, 0), STOP])
        await cpu.run({1: 128, 5: 0}, 3, 2)
        assert await cpu.host(0) == 0xF00DFACE
        assert await cpu.host(4) == 59
        # Restart after a fault to observe any accidental destination write.
        await cpu.program(64, [store(3, 0, 8), STOP])
        await cpu.run({1: 64}, 1)
        assert await cpu.host(8) == 71


@cocotb.test()
async def lock_and_cancel(dut: HierarchyObject) -> None:
    cpu = Core(dut)
    await cpu.reset()
    await cpu.host(0, 77)
    await cpu.program(0, [0x6F])
    await cpu.program(16, [STOP])
    await cpu.launch({0: 0, 4: 0})
    for _ in range(40):
        await cpu.host(0, STOP, instruction=True)
        await cpu.host(0, 0)
    dut.start_pcs.value = 16
    dut.start_mask.value = 1
    dut.start.value = 1
    await cpu.tick()
    dut.start.value = 0
    for _ in range(10):
        await cpu.tick()
    assert int(dut.active.value) == 17 and int(dut.retired.value) > 0
    await cpu.reset()
    # Check host write protection again with a naturally terminating program.
    await cpu.host(0, 88)
    await cpu.program(0, [imm(1, 0, 10), imm(1, 1, -1), branch(1, 1, 0, -4), STOP])
    await cpu.launch({0: 0})
    await cpu.host(0, 99)
    await cpu.host(4, STOP, instruction=True)
    for _ in range(300):
        if not int(dut.running.value):
            break
        await cpu.tick()
    assert not int(dut.running.value)
    assert int(dut.retired.value) == 21 and int(dut.fault.value) == 0
    assert await cpu.host(0) == 88


def packed(values: list[int]) -> int:
    return sum((v & 255) << (8 * i) for i, v in enumerate(values))


@cocotb.test()
async def mac_window(dut: HierarchyObject) -> None:
    """Eight threads interleave random MAC commands. Each launch starts from zero."""
    cpu = Core(dut)
    await cpu.reset()
    rng = Random(0x3AC)
    for batch in range(24):
        expected: dict[int, int] = {}
        count = 0
        for thread in range(8):
            base = 1024 * thread
            code = [0x4F37, imm(31, 0, base) if base < 2048 else (base + 2048) >> 12 << 12 | 0xFB7]
            if base >= 2048:
                code.append(imm(31, 31, ((base + 2048) & 4095) - 2048))
            held, acc, slot = [0] * 4, [0] * 4, 0
            while len(code) < 112:
                kind = rng.choice(("a", "b", "b", "read", "read", "clear"))
                if kind == "read":
                    lane = rng.randrange(4)
                    code += [imm(1, 30, 16 + 4 * lane, 2, 3), store(1, 31, 512 + 4 * slot)]
                    expected[base + 512 + 4 * slot] = acc[lane] & MASK
                else:
                    values = [rng.choice((-128, -1, 0, 1, 127, rng.randrange(-128, 128)))
                              for _ in range(4)]
                    await cpu.host(base + 4 * slot, packed(values))
                    code += [imm(2, 31, 4 * slot, 2, 3),
                             store(2, 30, {"a": 0, "b": 4, "clear": 8}[kind])]
                    if kind == "a":
                        held = values
                    elif kind == "b":
                        acc = [s + x * y for s, x, y in zip(acc, held, values)]
                    else:
                        acc = [0] * 4
                slot += 1
            count += len(code)
            await cpu.program(512 * thread, code + [STOP])
        await cpu.run({t: 512 * t for t in range(8)}, count)
        for address, value in expected.items():
            assert await cpu.host(address) == value, (batch, address, value)


@cocotb.test()
async def mac_faults(dut: HierarchyObject) -> None:
    """Every access near the window either works or faults. Data RAM never aliases it."""
    cpu = Core(dut)
    await cpu.reset()
    pattern = {4 * i: 0xA5000000 + i for i in range(12)}
    for address, value in pattern.items():
        await cpu.host(address, value)
    # A stopped load must leave x3 alone. This program saves x3 for the check.
    await cpu.program(64, [store(3, 0, 256), STOP])

    async def access(page: int, word: int, legal: bool) -> None:
        await cpu.program(0, [page | 0xF37, imm(3, 0, 77), word, STOP])
        await cpu.run({6: 0}, 3 if legal else 2, 0 if legal else 64)
        if not legal:
            await cpu.run({6: 64}, 1)
            assert await cpu.host(256) == 77

    # Offsets that are legal at 0x4000 must fault when any higher address bit is set.
    for bit in range(15, 32):
        for word in ([store(3, 30, o) for o in (0, 4, 8, 32)] +
                     [imm(3, 30, o, 2, 3) for o in (16, 20, 24, 28)]):
            await access(0x4000 | 1 << bit, word, False)
    assert int(dut.digit.value) == 0                # no fault may light the display
    shown = False
    for offset in range(-4, 40):
        for is_store in (False, True):
            for fn in ((0, 1, 2) if is_store else (0, 1, 2, 4, 5)):
                word = store(0, 30, offset, fn) if is_store else imm(3, 30, offset, fn, 3)
                size = 1 << (fn & 3)
                ram = offset < 0 and offset % size == 0
                legal = ram or (fn == 2 and offset in ((0, 4, 8, 32) if is_store else (16, 20, 24, 28)))
                await access(0x4000, word, legal)
                shown |= is_store and legal and offset == 32
                assert int(dut.digit.value) == 16 * shown
    for address, value in pattern.items():
        assert await cpu.host(address) == value


@cocotb.test()
async def display_contention(dut: HierarchyObject) -> None:
    """One thread counts 1 to 9 on the display while seven others compete for the port."""
    cpu = Core(dut)
    rng = Random(1)
    for shower in (1, 5) * 10:                      # once on each fetch path
        await cpu.reset()
        pcs = {t: 512 * t for t in range(8)}
        count = 0
        for t, pc in pcs.items():
            base = 256 * t
            # x30 = 0x4020, so ADDI x5,x30,0 computes the display address without a store.
            code = [0x4F37, imm(30, 30, 32), imm(4, 0, 0x7E), imm(31, 0, base)]
            for i in range(1, 10):
                if t == shower:
                    code += [imm(1, 0, 0x50 + i), store(1, 30, 0), store(1, 31, 4 * i)]
                else:
                    code += [rng.choice((store(4, 31, 4 * i), imm(5, 30, 0), imm(5, 31, 4, 2, 3)))
                             for _ in range(3)]
            count += len(code)
            if t in (2, 6):                         # a byte store and a load from the display fault
                code.append(store(4, 30, 0, 0) if t == 2 else imm(5, 30, 0, 2, 3))
            await cpu.program(pc, code + [STOP])
        await cpu.launch(pcs)
        seen: list[int] = []
        while int(dut.running.value):
            await cpu.tick()
            digit = int(dut.digit.value)
            if digit and seen[-1:] != [digit]:
                seen.append(digit)
        assert seen == [16 + i for i in range(1, 10)], (shower, seen)
        assert int(dut.fault.value) == 0x44
        assert int(dut.retired.value) == count
        for i in range(1, 10):
            assert await cpu.host(256 * shower + 4 * i) == 0x50 + i


@cocotb.test()
async def display_leaves_mac(dut: HierarchyObject) -> None:
    """A display store between DOT_A and DOT_B changes neither the held bytes nor the sums."""
    cpu = Core(dut)
    await cpu.reset()
    await cpu.program(0, [0x4F37, imm(1, 0, 3), imm(2, 0, 9), store(0, 30, 8), store(1, 30, 0),
                          store(2, 30, 32), store(1, 30, 4), imm(4, 30, 16, 2, 3),
                          store(4, 0, 0), STOP])
    await cpu.run({6: 0}, 9)
    assert await cpu.host(0) == 9 and int(dut.digit.value) == 16 + 9


@cocotb.test()
async def classify_digits(dut: HierarchyObject) -> None:
    """The digit program must equal the integer reference: hidden values, scores, answer."""
    cpu = Core(dut)
    model, images, _ = load()
    # Real images never reach the upper clamp or a tied score, so force both.
    random = np.random.default_rng(1)
    w2 = random.integers(-128, 0, (10, 32)).astype(np.int8)
    w2[[3, 7]] = 127
    extreme = Model(random.integers(-128, 128, (32, 196)).astype(np.int8),
                    np.zeros(32, np.int32), 5, w2, np.zeros(10, np.int32))
    hidden, scores = infer(extreme, images[0])
    assert (hidden == 127).any() and (hidden == 0).any()
    assert scores[3] == scores[7] == scores.max() > 0

    async def write(address: int, raw: bytes) -> None:
        for i in range(0, len(raw), 4):
            await cpu.host(address + i, int.from_bytes(raw[i:i + 4], "little"))

    async def read(address: int, size: int) -> bytes:
        return b"".join([(await cpu.host(address + i)).to_bytes(4, "little")
                         for i in range(0, size, 4)])

    # One reset per program. Later images reuse the memory the program left behind.
    # Threads run at nearly equal speed, which hides a missing barrier. So one thread
    # starts late and is held again before layer 2. In the ninth image none is late.
    delay = [imm(5, 0, 600), imm(5, 5, -1), branch(1, 5, 0, -4)]
    for use_mac, model, count in ((True, model, 9), (False, model, 2),
                                  (True, extreme, 1), (False, extreme, 1)):
        await cpu.reset()
        code, starts = digits.program(model.shift, use_mac)
        await cpu.program(0, code)
        await write(digits.W1, digits.memory(model))
        late, held = 4 * len(code), 4 * len(code) + 16
        second = imm(21, 22, 0)                     # first instruction of layer 2
        assert code.count(second) == 1
        split = 4 * code.index(second)
        await cpu.program(split, [digits.jump(held - split)])
        for slow, image in enumerate(images[:count]):
            pcs = dict(enumerate(starts))
            if slow in pcs:
                await cpu.program(late, delay + [digits.jump(pcs[slow] - late - 12)])
                pcs[slow] = late
            await cpu.program(held, [second, imm(5, 0, slow), branch(1, 5, 31, 16), *delay,
                                     digits.jump(split + 4 - held - 24)])
            await write(digits.IMAGE, image.tobytes())
            await write(digits.ANSWER, b"cccc")
            await cpu.launch(pcs)
            while int(dut.running.value):
                assert int(dut.cycles.value) < 400_000
                await cpu.tick()
            assert int(dut.fault.value) == 0
            answer = int.from_bytes(await read(digits.ANSWER, 4), "little")
            assert int(dut.digit.value) == 16 + answer
            digits.check(model, image, await read(digits.HID, 32),
                         await read(digits.SCORES, 40), answer)
            assert await read(digits.FLAGS1, 64) == bytes(64)
            dut._log.info("digit %d, mac %d, held thread %s: %d cycles, %d retired",
                          answer, use_mac, slow if slow < 8 else "none",
                          int(dut.cycles.value), int(dut.retired.value))
