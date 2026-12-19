"""Check D2 wire bytes, dependency order, complete batches, and dashboard frontiers."""
import hashlib
import json
from pathlib import Path
import unittest

from benchmarks.mac_lab import reorder
from benchmarks.mac_report import report
from dashboard.hardware import run_workload
from dashboard.records import Store
from tests.test_a1_evidence import RecordedPort


class D2Evidence(unittest.TestCase):
    def test_dashboard(self) -> None:
        self.assertEqual(report(), json.loads(Path("dashboard/web/mac_dse.json").read_text()))

    def test_replay(self) -> None:
        rows = {r["id"]: r for r in Store(Path("results/records")).load()}
        seen: set[str] = set()
        for r in rows.values():
            if r.get("campaign") != "MAC exploration D2" or r["source"] != "board":
                continue
            impl = rows[r["linked_implementation"]]
            self.assertEqual((impl["status"], impl["timing"], r["status"]), ("pass",)*3)
            for key in ("commit", "config", "ff", "lut", "dsp"):
                self.assertEqual(impl[key], r[key])
            mode = impl["config"]["mac_mode"]
            build = r["commit"][:7] + str(mode)
            self.assertEqual(r["build_id"], "0x" + build)
            artifact = r["artifacts"][0]
            path = Path(artifact["path"])
            self.assertEqual(path.parent.name, build)
            self.assertNotIn(path.as_posix(), seen)
            seen.add(path.as_posix())
            raw = path.read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), artifact["sha256"])
            capture = json.loads(raw)
            name, _, window = path.stem.partition("-w")
            baseline = json.loads(Path(f"results/evidence/a1/2ac4b289/{name}.json").read_text())
            workload = baseline["workload"]
            if window:
                workload = reorder(workload, int(window))
            self.assertEqual(workload, capture["workload"])
            digest = hashlib.sha256(json.dumps(workload, sort_keys=True).encode()).hexdigest()
            self.assertEqual(r["workload_sha256"], digest)
            ref = iter(capture["result"]["reference"]["results"])
            flags: dict[int, bool] = {}
            depth = impl["config"].get("depth", 1)
            for groups, batch in zip(capture["c_issue_groups"], r["batches"], strict=True):
                self.assertEqual((sum(groups), len(groups)+depth), (batch["entries"], batch["cycles"]))
                for count in groups:
                    self.assertIn(count, range(1,5))
                    for i in range(count):
                        op = next(ref)
                        wide = mode == 9 or (mode == 8 and i == 0) or op.get("min_mode") == "8x8"
                        flags[op["tag"]] = wide and "error" not in op
            self.assertIsNone(next(ref, None))
            port = RecordedPort(capture["result"]["transcript"])
            actual = run_workload(port, workload, int(build,16), wide_by_tag=flags)
            self.assertIsNone(next(port.frames, None))
            self.assertEqual(actual, capture["result"])
            self.assertEqual((actual["cycles"], actual["mismatches"], actual["missing_tags"]),
                             (r["cycles"], [], []))

            def results(data: dict) -> dict[int, tuple[int, int, bool]]:
                return {v["tag"]: (v["context"], v["result"], v["error"]) for v in data["responses"]}

            self.assertEqual(results(actual), results(baseline["result"]))
        self.assertEqual(seen, {p.as_posix() for p in Path("results/evidence/d2").glob("*/*.json")})
        self.assertTrue(seen)
