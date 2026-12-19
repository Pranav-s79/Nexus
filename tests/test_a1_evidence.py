"""Offline integrity and cross-design checks for the physical MAC ablation."""
import hashlib
import json
from pathlib import Path
import unittest

from dashboard.hardware import run_workload
from dashboard.records import Store


class RecordedPort:
    def __init__(self, frames: list[dict[str, str]]) -> None:
        self.frames = iter(frames)
        self.reply = b""

    def write(self, request: bytes) -> int:
        pair = next(self.frames)
        if request != bytes.fromhex(pair["tx"]):
            raise ValueError("Request differs from capture")
        self.reply = bytes.fromhex(pair["rx"])
        return len(request)

    def read(self, size: int) -> bytes:
        if len(self.reply) != size:
            raise ValueError("Wrong frame length")
        return self.reply


class PhysicalAblation(unittest.TestCase):
    def test_replay(self) -> None:
        records = {r["id"]: r for r in Store(Path("results/records")).load()}
        seen: set[tuple[str, float, str]] = set()
        cycles: dict[tuple[str, str], int] = {}
        for r in records.values():
            if r.get("campaign") != "MAC ablation A1" or r["source"] != "board":
                continue
            with self.subTest(record=r["id"]):
                build = records[r["linked_implementation"]]
                self.assertEqual((build["timing"], build["status"], r["status"]), ("pass",)*3)
                clock, = [c["mhz"] for c in build["clocks"] if c["name"] == "core"]
                self.assertEqual(clock, r["clock_mhz"])
                for field in ("architecture", "config", "lut", "ff", "commit"):
                    self.assertEqual(build[field], r[field])
                artifact = r["artifacts"][0]
                raw = Path(artifact["path"]).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), artifact["sha256"])
                case = json.loads(raw)
                workload, result = case["workload"], case["result"]
                digest = hashlib.sha256(json.dumps(workload, sort_keys=True).encode()).hexdigest()
                self.assertEqual(digest, r["workload_sha256"])
                key = (r["architecture"], clock, digest)
                self.assertNotIn(key, seen)
                seen.add(key)
                mode = r["config"]["mac_mode"]
                self.assertEqual(r["build_id"], "0x" + r["commit"][:7] + str(mode))
                flags: dict[int, bool] = {}
                ref = iter(result["reference"]["results"])
                for groups, batch in zip(case["c_issue_groups"], result["batches"], strict=True):
                    self.assertEqual((sum(groups), len(groups)+1), (batch["entries"], batch["cycles"]))
                    for count in groups:
                        self.assertIn(count, range(1, 5))
                        for port in range(count):
                            op = next(ref)
                            wide = mode in (3,6,9) or (mode == 8 and port == 0) or op.get("min_mode") == "8x8"
                            flags[op["tag"]] = wide and "error" not in op
                self.assertIsNone(next(ref, None))
                replay = RecordedPort(result["transcript"])
                actual = run_workload(replay, workload, int(r["build_id"], 16), wide_by_tag=flags)
                self.assertEqual(actual, result)
                self.assertIsNone(next(replay.frames, None))
                self.assertEqual((actual["mismatches"], actual["missing_tags"]), ([], []))
                self.assertEqual(actual["cycles"], r["cycles"])
                # Direct8 and B3b use the same issue law. Storage and clock must preserve it.
                policy = "fixed4ports" if mode in (6,9) else str(mode)
                self.assertEqual(cycles.setdefault((policy, digest), r["cycles"]), r["cycles"])
        expected = {
            (r["architecture"], next(c["mhz"] for c in r["clocks"] if c["name"] == "core"))
            for r in records.values()
            if r.get("campaign") == "MAC ablation A1"
            and r["source"] == "implementation" and r["timing"] == "pass"
        }
        workloads = {digest for _, _, digest in seen}
        self.assertEqual(len(workloads), 9)
        self.assertEqual(seen, {(arch, mhz, digest) for arch, mhz in expected for digest in workloads})
