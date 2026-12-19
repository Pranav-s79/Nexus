"""Dashboard data processing, ingestion, job templates, workload validation, lab link and server guards."""
import json
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from dashboard import golden, hardware, ingest, runner, server
from dashboard.records import RecordConflict, RecordError, Store, compare, derive, validate
from fpga.frames import frame

BASE = {"schema_version": 1, "id": "t-1", "source": "implementation", "demo": False, "status": "pass",
        "timing": "pass", "mismatches": 0, "comparison_group": "g", "workload_sha256": "w", "unit": "instruction",
        "scope": "s", "clock_policy": "c"}


class Records(unittest.TestCase):
    def test_qualification(self) -> None:
        self.assertTrue(derive(BASE)["qualified"])
        for change, reason in ((dict(timing="fail"), "timing not closed"), (dict(demo=True), "demonstration data"),
                               (dict(source="python_model"), "not post-route or board evidence"),
                               (dict(mismatches=None), "no linked correctness evidence"),
                               (dict(mismatches=3), "result mismatches"), (dict(status="fail"), "run status is fail")):
            out = derive({**BASE, **change})
            self.assertFalse(out["qualified"])
            self.assertIn(reason, out["qualification"])
        self.assertTrue(derive({**BASE, "mismatches": None, "linked_verification": "x"})["qualified"])

    def test_derived_metrics(self) -> None:
        out = derive({**BASE, "work": 100, "cycles": 50, "target_mhz": 100, "wns_ns": -2.5, "lut": 2000})
        self.assertEqual(out["ipc"], 2)
        self.assertAlmostEqual(out["fmax_est_mhz"], 80)
        self.assertIn("throughput_per_s", out["unknown"])  # no clock recorded: never assumed
        timed = derive({**BASE, "work": 100, "cycles": 50, "clock_mhz": 100, "lut": 2000})
        self.assertEqual(timed["throughput_per_s"], 200)
        self.assertEqual(timed["throughput_per_klut"], 100)
        untimed = derive({**BASE, "timing": "fail", "work": 100, "cycles": 50, "clock_mhz": 100})
        self.assertNotIn("throughput_per_s", untimed)
        self.assertNotIn("ipc", derive({**BASE, "work": 1, "cycles": 0}))

    def test_compare_refuses_incompatible(self) -> None:
        base = {**BASE, "ipc": 1.0}
        rows = compare(base, [{**BASE, "id": "a", "ipc": 1.5}, {**BASE, "id": "b", "ipc": 3.0, "workload_sha256": "other"}], "ipc")
        self.assertAlmostEqual(rows[0]["improvement_pct"], 50)
        self.assertFalse(rows[1]["compatible"])
        self.assertIsNone(rows[1]["delta"])
        self.assertIn("workload_sha256", rows[1]["reasons"][0])
        lat = compare({**BASE, "latency_mean": 4}, [{**BASE, "latency_mean": 2}], "latency_mean")
        self.assertAlmostEqual(lat[0]["improvement_pct"], 50)  # lower is better

    def test_validate_and_store(self) -> None:
        self.assertEqual(validate(BASE), [])
        self.assertTrue(any("clock_mhz" in e for e in validate({**BASE, "source": "board"})))
        self.assertTrue(any("contradicts" in e for e in validate({**BASE, "evidence": "measured"})))
        self.assertTrue(validate({**BASE, "lut": -1}))
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            self.assertTrue(store.add(BASE))
            self.assertFalse(store.add(BASE))
            with self.assertRaises(RecordConflict):
                store.add({**BASE, "lut": 5})
            with self.assertRaises(RecordError):
                store.add({**BASE, "id": "../escape"})
            self.assertEqual(store.load()[0]["evidence"], "estimated")


TIMING = """\
| Design       : nexus_backend
| Command      : report_timing_summary -file route_timing.rpt
------------------------------------------------------------------------------------------------
    WNS(ns)      TNS(ns)  TNS Failing Endpoints  TNS Total Endpoints      WHS(ns)      THS(ns)  THS Failing Endpoints  THS Total Endpoints     WPWS(ns)     TPWS(ns)  TPWS Failing Endpoints  TPWS Total Endpoints
    -------      -------  ---------------------  -------------------      -------      -------  ---------------------  -------------------     --------     --------  ----------------------  --------------------
     -1.231      -20.500                     40                 1200        0.050        0.000                      0                 1200        4.500        0.000                       0                   600

Clock  Waveform(ns)       Period(ns)      Frequency(MHz)
-----  ------------       ----------      --------------
  core   {0.000 5.000}      10.000          100.000
1. checking no_input_delay (12)
"""

UTIL = """\
+-------------------------+------+-------+------------+-----------+-------+
|        Site Type        | Used | Fixed | Prohibited | Available | Util% |
+-------------------------+------+-------+------------+-----------+-------+
| Slice LUTs              | 1200 |     0 |          0 |     20800 |  5.77 |
| Slice Registers         |  900 |     0 |          0 |     41600 |  2.16 |
+----------+------+---------------------+
| Ref Name | Used | Functional Category |
+----------+------+---------------------+
| LUT6     |  500 |                 LUT |
| CARRY4   |   64 |          CarryLogic |
"""

JUNIT = """<testsuites><testsuite><properties><property name="random_seed" value="42"/></properties>
<testcase name="ok" classname="t" file="t.py" lineno="3" time="0.5" sim_time_ns="100"/>
<testcase name="bad" classname="t" time="0.1" sim_time_ns="10"><failure message="mismatch at 7"/></testcase>
<testcase name="skip" classname="t"><skipped/></testcase></testsuite></testsuites>"""

VCD = """$timescale 1ns $end
$scope module tb $end
$var wire 1 ! clk $end
$var wire 4 " data [3:0] $end
$upscope $end
$enddefinitions $end
#0
0!
b0000 "
#5
1!
b1010 "
#10
0!
x!
"""


class Ingest(unittest.TestCase):
    def test_registered_paths_do_not_replace_all_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "utilization_route.rpt").write_text("| Command : report_utilization\n" + UTIL)
            (root / "timing_route.rpt").write_text(TIMING)
            header = "| Command : report_timing\n"
            (root / "worst.rpt").write_text(header + "Slack (VIOLATED) : -1.231ns\n")
            original, = ingest.vivado_records(root, root)
            self.assertNotIn("registered_data_path_ns", original["metrics"])
            report = root / "registered_paths.rpt"
            report.write_text(header + "Slack (MET) : 1.500ns\n"
                              "Data Path Delay: 8.500ns (logic 3.400ns (40%) route 5.100ns (60%))\n")
            updated, = ingest.vivado_records(root, root)
            self.assertNotEqual(updated["id"], original["id"])
            self.assertEqual(updated["paths"][0]["slack_ns"], -1.231)
            self.assertEqual(updated["timing"], "fail")
            self.assertEqual(updated["metrics"]["registered_setup_slack_ns"], 1.5)
            self.assertEqual(updated["metrics"]["registered_data_path_ns"], 8.5)
            self.assertEqual(updated["metrics"]["registered_route_ns"], 5.1)
            report.write_text(header)
            with self.assertRaisesRegex(ValueError, "No registered setup path"):
                ingest.vivado_records(root, root)

    def test_vivado_parsers(self) -> None:
        timing = ingest.parse_timing_summary(TIMING)
        self.assertEqual((timing["wns_ns"], timing["tns_failing"], timing["whs_ns"]), (-1.231, 40, 0.05))
        self.assertEqual(timing["clocks"], [{"name": "core", "period_ns": 10.0, "mhz": 100.0}])
        self.assertEqual(timing["check_timing"], {"no_input_delay": 12})
        util = ingest.parse_utilization(UTIL)
        self.assertEqual(util["sites"]["Slice LUTs"], {"used": 1200, "available": 20800})
        self.assertEqual(util["primitives"]["CARRY4"], 64)

    def test_junit(self) -> None:
        parsed = ingest.parse_junit(JUNIT)
        self.assertEqual(parsed["seed"], 42)
        self.assertEqual([c["status"] for c in parsed["cases"]], ["pass", "fail", "skipped"])
        self.assertEqual(parsed["cases"][1]["message"], "mismatch at 7")
        self.assertEqual(parsed["cases"][0]["line"], 3)

    def test_vcd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "w.vcd"
            path.write_text(VCD)
            self.assertEqual([s["name"] for s in ingest.parse_vcd(path)["signals"]], ["tb.clk", "tb.data[3:0]"])
            data = ingest.parse_vcd(path, ["tb.clk", "tb.data[3:0]"])
            self.assertEqual(data["end"], 10)
            self.assertEqual(data["changes"]["tb.clk"], [[0, "0"], [5, "1"], [10, "0"], [10, "x"]])
            self.assertEqual(data["changes"]["tb.data[3:0]"][-1], [5, "1010"])
            with self.assertRaises(ValueError):
                ingest.parse_vcd(path, ["tb.missing"])
            with self.assertRaises(ValueError):
                ingest.parse_vcd(path, ["tb.clk"], max_changes=2)


class Runner(unittest.TestCase):
    def test_expand_and_validate(self) -> None:
        template = runner.TEMPLATES["cycle-model"]
        points = runner.expand(template, {}, {"seed": [1, 2], "mode": ["scalar", "best_fit"]})
        self.assertEqual(len(points), 4)
        self.assertEqual({p["seed"] for p in points}, {1, 2})
        for bad in ({"seed": []}, {"seed": [1] * 600}):
            with self.assertRaises(ValueError):
                runner.expand(template, {}, bad)
        with self.assertRaises(ValueError):
            runner.expand(template, {"seed": 1}, {"seed": [2]})
        with self.assertRaises(ValueError):
            runner.expand(template, {"mode": "rm -rf"}, {})
        text = runner.Param("x", "text", "a")
        for hostile in ("a;b", "a b", "$(x)", "`x`", ""):
            with self.assertRaises(ValueError):
                text.check(hostile)


MAC_WORKLOAD = {"schema_version": 1, "signedness": "signed", "operations": [
    {"tag": 1, "op": "mac", "thread": 0, "acc": 0, "a": 19, "b": 35},
    {"tag": 2, "op": "mac", "thread": 0, "acc": 0, "a": -2, "b": 3},
    {"tag": 3, "op": "mac", "thread": 1, "acc": 2, "a": 200, "b": 1}]}


class Golden(unittest.TestCase):
    def test_mac_reference(self) -> None:
        check = golden.validate_workload(MAC_WORKLOAD)
        self.assertTrue(check["valid"], check["errors"])
        r = {x["tag"]: x for x in check["results"]}
        self.assertEqual((r[1]["state"], r[1]["min_mode"]), (665, "8x8"))
        self.assertEqual((r[2]["state"], r[2]["min_mode"]), (659, "4x4"))
        self.assertEqual(r[3]["error"], "out_of_range")
        wrap = golden.validate_workload({**MAC_WORKLOAD, "operations": [
            {"tag": i, "op": "mac", "thread": 0, "acc": 0, "a": -128, "b": -128} for i in range(1, 3)]})
        self.assertEqual(wrap["results"][-1]["state"], 32768)

    def test_rejections(self) -> None:
        op = MAC_WORKLOAD["operations"][0]
        for workload in ({**MAC_WORKLOAD, "signedness": None}, {**MAC_WORKLOAD, "operations": [op, op]},
                         {**MAC_WORKLOAD, "operations": [{**op, "width": 8}]}, {**MAC_WORKLOAD, "operations": [{**op, "thread": 8}]}):
            self.assertFalse(golden.validate_workload(workload)["valid"])
        self.assertTrue(golden.validate_workload({**MAC_WORKLOAD, "mode": "explicit", "operations": [{**op, "width": 8}]})["valid"])


class FakeBoard:
    """Protocol v1 MAC lab responder: accumulates in INT8 range, flags errors and wide products."""

    def __init__(self, build_id: int = 0x4E580001, wrong: int | None = None) -> None:
        self.build_id, self.wrong = build_id, wrong
        self.acc: dict[int, int] = {}
        self.pending, self.done, self.out = [], [], b""

    def write(self, data: bytes) -> None:
        command, sequence, payload = data[3], data[4], data[5:17]
        reply = b""
        if command == 0:
            self.acc, self.pending, self.done = {}, [], []
            reply = struct.pack("<I", self.build_id)
        elif command == 1:
            self.pending.append(payload)
            reply = bytes([len(self.pending)])
        elif command == 2:
            for p in self.pending:
                signed = bool(p[9] & 4)
                a, b, ctx, _, tag = struct.unpack("<iiBBH" if signed else "<IIBBH", p)
                low, high = (-128, 127) if signed else (0, 255)
                error = not (low <= a <= high and low <= b <= high)
                if not error:
                    self.acc[ctx] = (self.acc.get(ctx, 0) + a * b) & 0xFFFFFFFF
                wide = not all((-8 if signed else 0) <= v <= (7 if signed else 15) for v in (a, b))
                value = self.acc.get(ctx, 0) + (1 if tag == self.wrong else 0)
                self.done.append(struct.pack("<IHBB", 0 if error else value, tag, ctx, 1 if error else wide << 1))
            reply = struct.pack("<IB", 2 * len(self.pending), len(self.pending))
        elif command == 3:
            reply = self.done[payload[0]]
        elif command == 4:
            self.pending, self.done = [], []
        self.out = frame(command, sequence, reply)

    def read(self, n: int) -> bytes:
        out, self.out = self.out[:n], self.out[n:]
        return out


class Lab(unittest.TestCase):
    def test_archived_board_transcripts(self) -> None:
        root = Path(__file__).resolve().parents[1] / "results"
        captures = root / "evidence/b5-20261219"
        for path in captures.glob("*.json"):
            if path.name == "manifest.json":
                continue
            with self.subTest(capture=path.name):
                data = json.loads(path.read_text())
                frames = iter(data["result"]["transcript"])

                class Replay:
                    reply: bytes

                    def write(port, request: bytes) -> int:
                        pair = next(frames)
                        self.assertEqual(request, bytes.fromhex(pair["tx"]))
                        port.reply = bytes.fromhex(pair["rx"])
                        return len(request)

                    def read(port, size: int) -> bytes:
                        self.assertEqual(len(port.reply), size)
                        return port.reply

                result = hardware.run_workload(Replay(), data["workload"], 1)
                self.assertIsNone(next(frames, None))
                self.assertEqual(result, data["result"])
                self.assertEqual((result["mismatches"], result["missing_tags"]), ([], []))

    def test_valid_checksum_with_wrong_metadata(self) -> None:
        class Fault(FakeBoard):
            def write(self, data: bytes) -> None:
                super().write(data)
                if data[3] == command and (command == 1 or data[5] == index):
                    payload = bytearray(self.out[5:17])
                    payload[offset] ^= mask
                    self.out = frame(command, data[4], payload)

        for command, index, offset, mask in [(3,0,6,1), (3,0,7,2), (3,2,0,1), (3,0,4,3)]:
            with self.subTest(index=index, offset=offset):
                self.assertTrue(hardware.run_workload(Fault(), MAC_WORKLOAD)["mismatches"])
        command, offset, mask = 1, 0, 1
        with self.assertRaisesRegex(hardware.LinkError, "LOAD"):
            hardware.run_workload(Fault(), MAC_WORKLOAD)

    def test_replay_matches_reference(self) -> None:
        many = {**MAC_WORKLOAD, "operations": [{"tag": i, "op": "mac", "thread": i % 8, "acc": i % 4, "a": i % 100, "b": 3}
                                               for i in range(1, 40)]}
        result = hardware.run_workload(FakeBoard(), many, 0x4E580001)
        self.assertEqual((result["mismatches"], result["missing_tags"]), ([], []))
        self.assertEqual([b["entries"] for b in result["batches"]], [16, 16, 7])
        self.assertEqual(hardware.run_workload(FakeBoard(), MAC_WORKLOAD)["mismatches"], [])

    def test_detects_faults(self) -> None:
        self.assertEqual([m["tag"] for m in hardware.run_workload(FakeBoard(wrong=2), MAC_WORKLOAD)["mismatches"]], [2])
        with self.assertRaises(hardware.LinkError):
            hardware.run_workload(FakeBoard(), MAC_WORKLOAD, 0x12345678)
        silent = FakeBoard()
        silent.read = lambda n: b""
        with self.assertRaises(hardware.LinkError):
            hardware.run_workload(silent, MAC_WORKLOAD)

    def test_board_record_needs_clock(self) -> None:
        result = hardware.run_workload(FakeBoard(), MAC_WORKLOAD)
        with self.assertRaises(hardware.LinkError):
            hardware.board_record(result, MAC_WORKLOAD, "0" * 64, 0, "", "t.json", "1" * 64, None)
        record = hardware.board_record(result, MAC_WORKLOAD, "0" * 64, 100, "board oscillator", "t.json", "1" * 64, None)
        self.assertEqual(validate({"schema_version": 1, **record}), [])
        self.assertEqual(derive(record)["evidence"], "measured")


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        settings = {**server.load_settings(), "scan_roots": [], "hwflow_homes": [],
                    "results_dir": cls.tmp.name, "research_dir": cls.tmp.name}
        server.Handler.app = server.App(settings=settings)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def call(self, path: str, data: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
        request = urllib.request.Request(self.base + path, data=json.dumps(data).encode() if data is not None else None,
                                         headers=headers or {})
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def test_guards(self) -> None:
        self.assertEqual(self.call("/api/status")[0], 200)
        self.assertEqual(self.call("/api/status", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.call("/api/notebook", {"type": "note", "title": "x"})[0], 403)
        with tempfile.TemporaryDirectory() as directory:
            outside = Path(directory) / "outside.vcd"
            outside.touch()
            query = urllib.parse.urlencode({"path": str(outside)})
            self.assertEqual(self.call(f"/api/file?{query}")[0], 403)
            self.assertEqual(self.call(f"/api/vcd?{query}")[0], 403)

    def test_note_and_validation(self) -> None:
        status, note = self.call("/api/notebook", {"type": "hypothesis", "title": "Packing helps", "state": "open"}, {"X-Nexus": "1"})
        self.assertEqual(status, 200)
        self.assertEqual(self.call("/api/notebook")[1][0]["id"], note["id"])
        self.assertEqual(self.call("/api/notebook", {"type": "bogus", "title": "x"}, {"X-Nexus": "1"})[0], 400)
        status, check = self.call("/api/lab/validate", {"content": MAC_WORKLOAD}, {"X-Nexus": "1"})
        self.assertTrue(check["valid"])


if __name__ == "__main__":
    unittest.main()
