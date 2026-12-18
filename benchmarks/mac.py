"""Run matched, preloaded C-model MAC traces and preserve individual records."""
import ctypes as c
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile

SEED = 0x4E45585553
MODES = {2:"B2",3:"B3",4:"B4",5:"B5",6:"B3b",7:"B4d"}
Word = c.c_uint32
Trace = list[tuple[int,int,int]]


def trace(percent: int, burst: bool, dependent: bool) -> Trace:
    rng = random.Random(SEED)
    narrow = [i % 128 < 128*percent//100 for i in range(2048)]
    if not burst:
        rng.shuffle(narrow)
    return [(rng.randrange(16) if small else rng.randrange(16,256),
             rng.randrange(16), 0 if dependent else i%32) for i,small in enumerate(narrow)]


def simulate(lib: c.CDLL, operations: Trace, mode: int, stall: int) -> tuple[int,int]:
    if stall == 1 or stall < 0:
        raise ValueError("Use zero or a stall period of at least two cycles")
    state = (Word*35)()
    expected = [0]*32
    pos = cycles = blocked = 0
    pending = False
    while pos < len(operations) or pending:
        cycles += 1
        if pending and stall and cycles % stall == 0:
            blocked += 1
            continue
        window = operations[pos:pos+4]
        rows: list[int] = []
        for i,(a,b,ctx) in enumerate(window):
            width = 4 if max(a,b)<16 else 8
            if mode == 4 and i and (width == 8 or rows[6] == 8):
                break
            rows.extend([a,b,0,0,ctx,pos+i,width,i])
        replies = (Word*16)()
        n = lib.issue(state,(Word*32)(*rows),len(rows)//8,replies,True,True,mode)
        if window and not n:
            raise RuntimeError(f"No progress at {pos}")
        for i,(a,b,ctx) in enumerate(window[:n]):
            expected[ctx] = (expected[ctx]+a*b) & 0xffffffff
            if replies[i*4+1] or replies[i*4] != expected[ctx]:
                raise ValueError(f"Mismatch at {pos+i} in mode {mode}")
        pending = bool(n)
        pos += n
    if state[:32] != expected:
        raise ValueError("Final accumulator mismatch")
    return cycles,blocked


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def suite(directory: Path) -> None:
    directory.mkdir(parents=True,exist_ok=False)
    revision = subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    compiler = subprocess.check_output(["gcc","--version"],text=True).splitlines()[0]
    files = ["models/reference.c","models/issue.c","models/reference.h","benchmarks/mac.py"]
    hashes = {name:digest(Path(name).read_bytes()) for name in files}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"ref.so"
        subprocess.run(["gcc","-std=c11","-O2","-shared","-fPIC",*files[:2],"-o",path],check=True)
        lib = c.CDLL(str(path))
        ptr = c.POINTER(Word)
        lib.issue.argtypes = [ptr,ptr,Word,ptr,c.c_bool,c.c_bool,c.c_int]
        lib.issue.restype = Word
        for percent in range(0,101,25):
            for pattern in ("random","burst","chain","pressure"):
                if percent in (0,100) and pattern == "burst":
                    continue
                name = f"mac-v1-{percent}-{pattern}"
                ops = trace(percent,pattern=="burst",pattern=="chain")
                raw = json.dumps(ops).encode()
                artifact = directory/f"{name}.trace"
                artifact.write_bytes(raw)
                stall = 7 if pattern=="pressure" else 0
                for mode,label in MODES.items():
                    if mode==2 and percent<100:
                        continue
                    cycles,blocked = simulate(lib,ops,mode,stall)
                    config = dict(mac_mode=mode,contexts=32,stall_every=stall,
                                  arithmetic="unsigned mod 2^32",ports=4)
                    record = dict(schema_version=1,id=f"{name}-{label}-{revision[:8]}",
                        architecture=label,revision="V1",block="MAC",scope="Block",
                        workload=name,workload_id=name,comparison_group=name,unit="MAC",
                        source="c_model",demo=False,seed=SEED,commit=revision,status="pass",
                        timing=None,mismatches=0,tests=len(ops)+32,work=len(ops),cycles=cycles,
                        clock_mhz=None,target_mhz=None,lut=None,ff=None,dsp=None,bram=None,
                        wns_ns=None,whs_ns=None,clock_policy="cycle model",config=config,
                        stalls={"writeback":blocked},artifacts=[artifact.name],
                        workload_hash=digest(raw),source_hashes=hashes,compiler=compiler,
                        config_hash=digest(json.dumps(config,sort_keys=True).encode()),
                        notes="Preloaded, first presentation through last drain. B4 uses legal prefix plans.")
                    (directory/f"{record['id']}.json").write_text(json.dumps(record,indent=2)+"\n")
                    print(name,label,cycles)


if __name__ == "__main__":
    suite(Path(sys.argv[1]))
