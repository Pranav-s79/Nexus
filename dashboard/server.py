"""Local HTTP API and static frontend. Standard library only.

Binds to 127.0.0.1. Requests must name a loopback host, and state-changing requests must carry the
X-Nexus header (which a cross-site form cannot set), because job endpoints launch local commands.
"""

from __future__ import annotations

import json
import mimetypes
import re
import threading
import traceback
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dashboard import golden, hardware, ingest, runner
from dashboard.records import CONTROLLED, FIELDS, MATCHED_BANDWIDTH, RTL_DEFAULTS, RecordError, Store, compare, enrich, join_perf_area

REPO = Path(__file__).resolve().parents[1]
WEB = Path(__file__).resolve().parent / "web"
HEAVY = ("paths", "testcases", "resources", "primitives", "drc", "commands", "check_timing")
NOTE_TYPES = ("hypothesis", "method", "decision", "observation", "conclusion", "note")
HYPOTHESIS_STATES = ("open", "supported", "rejected", "revised", None)
MIME = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".txt": "text/plain",
        ".rpt": "text/plain", ".log": "text/plain", ".xml": "text/plain", ".vcd": "text/plain",
        ".sv": "text/plain", ".v": "text/plain", ".tcl": "text/plain", ".xdc": "text/plain", ".md": "text/plain",
        ".py": "text/plain"}


def load_settings(repo: Path = REPO) -> dict:
    settings = json.loads((repo / "dashboard" / "config.json").read_text(encoding="utf-8"))
    local = repo / "dashboard" / "config.local.json"
    if local.exists():
        overrides = json.loads(local.read_text(encoding="utf-8"))
        extra_roots = overrides.pop("extra_scan_roots", [])
        settings.update(overrides)
        settings["scan_roots"] = settings["scan_roots"] + extra_roots
    return settings


class App:
    """Application state shared by request handlers."""

    def __init__(self, repo: Path = REPO, settings: dict | None = None) -> None:
        self.repo = repo
        self.settings = settings if settings is not None else load_settings(repo)
        self.results = repo / self.settings.get("results_dir", "results")
        self.research = repo / self.settings.get("research_dir", "research")
        self.store = Store(self.results / "records")
        self.runner = runner.Runner(repo, self.results / "jobs", self.store, self.settings)
        self.ingest_lock = threading.Lock()
        self._enriched: tuple[int, list[dict]] | None = None

    def path(self, value: str) -> Path:
        path = Path(value).expanduser()
        return path if path.is_absolute() else self.repo / path

    def scan_roots(self) -> list[Path]:
        roots = [self.path(root) for root in self.settings["scan_roots"]]
        return roots + [self.path(home) for home in self.settings.get("hwflow_homes", [])]

    def allowed_roots(self) -> list[Path]:
        return [self.repo.resolve(), *(root.resolve() for root in self.scan_roots() if root.exists())]

    def records(self) -> list[dict]:
        raw = self.store.load()
        key = hash(tuple(id(record) for record in raw))
        if self._enriched is None or self._enriched[0] != key:
            self._enriched = (key, enrich(raw))
        return self._enriched[1]

    def ingest(self) -> dict:
        with self.ingest_lock:
            return ingest.scan(self.scan_roots(), self.store)


def summarize(record: dict) -> dict:
    return {key: value for key, value in record.items() if key not in HEAVY}


def json_file(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class Handler(BaseHTTPRequestHandler):
    app: App
    server_version = "NexusDashboard/1"

    def log_message(self, format: str, *args) -> None:  # quieter console: errors only
        if args and str(args[1]).startswith(("4", "5")):
            super().log_message(format, *args)

    # -- plumbing
    def send_json(self, value: object, status: int = 200) -> None:
        body = json.dumps(value, default=str, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def fail(self, status: int, message: str) -> None:
        self.send_json({"error": message}, status)

    def body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 16 << 20:
            raise ValueError("request body too large")
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("request body must be a JSON object")
        return data

    def trusted(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        return host in ("127.0.0.1", "localhost", "::1")

    def do_GET(self) -> None:
        self.dispatch("GET")

    def do_POST(self) -> None:
        if self.headers.get("X-Nexus") != "1":
            return self.fail(HTTPStatus.FORBIDDEN, "missing X-Nexus header")
        self.dispatch("POST")

    def dispatch(self, method: str) -> None:
        if not self.trusted():
            return self.fail(HTTPStatus.FORBIDDEN, "dashboard only answers loopback hosts")
        url = urlparse(self.path)
        query = {key: values[-1] for key, values in parse_qs(url.query).items()}
        try:
            if not url.path.startswith("/api/"):
                return self.static(url.path)
            for pattern, verb, handler in ROUTES:
                match = re.fullmatch(pattern, url.path)
                if match and verb == method:
                    return handler(self, query, *match.groups())
            self.fail(HTTPStatus.NOT_FOUND, f"no route {method} {url.path}")
        except (ValueError, KeyError, RecordError) as exc:
            self.fail(HTTPStatus.BAD_REQUEST, str(exc))
        except FileNotFoundError as exc:
            self.fail(HTTPStatus.NOT_FOUND, str(exc))
        except Exception as exc:  # surface server bugs to the UI rather than hanging
            traceback.print_exc()
            self.fail(HTTPStatus.INTERNAL_SERVER_ERROR, f"{type(exc).__name__}: {exc}")

    def static(self, path: str) -> None:
        relative = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (WEB / relative).resolve()
        if WEB.resolve() not in target.parents or not target.is_file():
            return self.fail(HTTPStatus.NOT_FOUND, "not found")
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(target.suffix, mimetypes.guess_type(target.name)[0] or "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # -- status and records
    def status(self, query: dict) -> None:
        app = self.app
        records = app.records()
        tools = {}
        for name in ("vivado", "wsl", "hwflow"):
            ok, detail = app.runner.available(name)
            tools[name] = {"available": ok, "detail": detail}
        self.send_json({
            "repo": str(app.repo), "commit": runner.git(app.repo, "rev-parse", "--short", "HEAD"),
            "dirty": bool(runner.git(app.repo, "status", "--porcelain")),
            "records": len(records), "tools": tools,
            "scan_roots": [{"path": str(root), "exists": root.exists()} for root in app.scan_roots()],
            "jobs_running": sum(job.status == "running" for job in app.runner.jobs.values()),
            "jobs_queued": sum(job.status == "queued" for job in app.runner.jobs.values()),
        })

    def list_records(self, query: dict) -> None:
        self.send_json([summarize(record) for record in self.app.records()])

    def get_record(self, query: dict, record_id: str) -> None:
        for record in self.app.records():
            if record["id"] == record_id:
                return self.send_json(record)
        raise FileNotFoundError(f"no record {record_id}")

    def check_artifacts(self, query: dict, record_id: str) -> None:
        record = next((r for r in self.app.records() if r["id"] == record_id), None)
        if record is None:
            raise FileNotFoundError(f"no record {record_id}")
        rows = []
        for item in record.get("artifacts") or []:
            path = Path(item.get("path", ""))
            state = "missing"
            if path.is_file():
                state = "intact" if ingest.file_sha256(path) == item.get("sha256") else "modified"
            rows.append({**item, "state": state})
        self.send_json(rows)

    def fields(self, query: dict) -> None:
        self.send_json({"fields": FIELDS, "controlled": CONTROLLED, "matched_bandwidth": MATCHED_BANDWIDTH,
                        "rtl_defaults": RTL_DEFAULTS})

    def perf_area(self, query: dict) -> None:
        self.send_json(join_perf_area(self.app.records()))

    def compare_records(self, query: dict) -> None:
        data = self.body()
        records = {record["id"]: record for record in self.app.records()}
        baseline = records[data["baseline"]]
        candidates = [records[record_id] for record_id in data.get("ids", [])]
        controlled = tuple(data.get("controlled") or CONTROLLED)
        self.send_json(compare(baseline, candidates, data["metric"], controlled))

    def do_ingest(self, query: dict) -> None:
        self.send_json(self.app.ingest())

    def import_runs(self, query: dict) -> None:
        """Import a schema-v1 run file (C model, board, external tool). Stored as uploaded."""
        data = self.body()
        if not ingest.is_run_file(data):
            raise ValueError("expected {\"schema_version\": 1, \"runs\": [...]}")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        directory = self.app.results / "incoming"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"import-{stamp}-{uuid.uuid4().hex[:6]}.json"
        added, errors = [], []
        for record in ingest.run_file_records(data, None):
            try:
                if self.app.store.add({**record, "imported_from": path.name}):
                    added.append(record["id"])
            except (RecordError, ValueError) as exc:
                errors.append(f"{record.get('id')}: {exc}")
        if added:
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.send_json({"added": added, "errors": errors, "saved_as": str(path) if added else None})

    def raw_file(self, query: dict) -> None:
        path = Path(query.get("path", "")).resolve()
        if not any(root == path or root in path.parents for root in self.app.allowed_roots()):
            return self.fail(HTTPStatus.FORBIDDEN, "path is outside the repository and configured scan roots")
        if not path.is_file():
            raise FileNotFoundError(str(path))
        limit = int(query.get("limit", 8 << 20))
        with path.open("rb") as stream:
            data = stream.read(limit)
        textual = path.suffix in MIME and MIME[path.suffix].startswith("text")
        self.send_response(200)
        self.send_header("Content-Type", (MIME.get(path.suffix) or "application/octet-stream")
                         + ("; charset=utf-8" if textual else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Truncated", "1" if path.stat().st_size > len(data) else "0")
        if not textual:
            self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
        self.end_headers()
        self.wfile.write(data)

    # -- architecture
    def architecture(self, query: dict) -> None:
        data = json_file(Path(__file__).resolve().parent / "architecture.json")
        records = self.app.records()
        for component in data["components"]:
            component["file_state"] = [{"path": name, "exists": (self.app.repo / name).exists()}
                                       for name in component.get("files", [])]
            blocks = set(component.get("blocks", []))
            related = [r for r in records if r.get("block") in blocks]
            component["evidence"] = {}
            for record in related:
                counts = component["evidence"].setdefault(record["source"], {"pass": 0, "fail": 0, "other": 0})
                counts[record["status"] if record["status"] in ("pass", "fail") else "other"] += 1
        self.send_json(data)

    # -- experiments and jobs
    def templates(self, query: dict) -> None:
        self.send_json([dict(t.describe(), available=self.app.runner.available(t.requires)[0],
                             availability=self.app.runner.available(t.requires)[1])
                        for t in runner.TEMPLATES.values()])

    def experiments(self, query: dict) -> None:
        directory = self.app.research / "experiments"
        items = [json_file(path) for path in sorted(directory.glob("*.json"))] if directory.is_dir() else []
        jobs = self.app.runner.jobs
        for item in items:
            states = [jobs[job].status if job in jobs else "missing" for job in item.get("jobs", [])]
            item["progress"] = {state: states.count(state) for state in set(states)}
        self.send_json(items)

    def save_experiment(self, query: dict) -> None:
        self.send_json(runner.save_experiment(self.app.research / "experiments", self.body(), self.app.repo))

    def launch(self, query: dict, experiment_id: str) -> None:
        self.send_json(runner.launch_experiment(self.app.research / "experiments", experiment_id, self.app.runner))

    def submit_job(self, query: dict) -> None:
        data = self.body()
        job = self.app.runner.submit(data["template"], data.get("params") or {}, data.get("experiment"))
        self.send_json(job.__dict__)

    def jobs(self, query: dict) -> None:
        jobs = sorted(self.app.runner.jobs.values(), key=lambda job: job.created_at, reverse=True)
        self.send_json([job.__dict__ for job in jobs[: int(query.get("limit", 200))]])

    def job_log(self, query: dict, job_id: str) -> None:
        if job_id not in self.app.runner.jobs:
            raise FileNotFoundError(job_id)
        directory = self.app.runner.directory(job_id)
        offset = int(query.get("offset", 0))
        parts = []
        for name in ("log.txt", "stderr.txt"):
            path = directory / name
            if path.exists() and path.stat().st_size:
                with path.open("rb") as stream:
                    stream.seek(offset if name == "log.txt" else 0)
                    parts.append((name, stream.read(1 << 20).decode("utf-8", errors="replace")))
        size = (directory / "log.txt").stat().st_size if (directory / "log.txt").exists() else 0
        self.send_json({"job": self.app.runner.jobs[job_id].__dict__, "size": size, "parts": parts,
                        "directory": str(directory)})

    def cancel_job(self, query: dict, job_id: str) -> None:
        self.send_json(self.app.runner.cancel(job_id).__dict__)

    # -- golden model, timeline, waveforms, lab
    def vectors(self, query: dict) -> None:
        self.send_json(golden.vectors(query.get("workload", "mixed"), int(query.get("operations", 2048)),
                                      int(query.get("seed", str(golden.V1_SEED)), 0), int(query.get("threads", 8)),
                                      int(query.get("offset", 0)), min(int(query.get("limit", 200)), 2000)))

    def manifest(self, query: dict) -> None:
        self.send_json(golden.manifest_check(self.app.repo, self.app.records()))

    def timeline(self, query: dict) -> None:
        overrides = {key: int(query[key]) for key in ("lanes", "threads", "issue_depth", "result_depth",
                                                       "input_ports", "output_ports", "shift_units") if key in query}
        self.send_json(golden.timeline(query.get("workload", "mixed"), query.get("mode", "best_fit"),
                                       int(query.get("operations", 256)), int(query.get("seed", str(golden.V1_SEED)), 0),
                                       int(query.get("start", 0)), int(query.get("cycles", 64)), **overrides))

    def waveforms(self, query: dict) -> None:
        found = []
        for record in self.app.records():
            for item in record.get("artifacts") or []:
                if item.get("role") == "waveform":
                    found.append({"path": item["path"], "record": record["id"], "block": record.get("block"),
                                  "exists": Path(item["path"]).is_file()})
        self.send_json(found)

    def vcd(self, query: dict) -> None:
        path = Path(query.get("path", "")).resolve()
        if not any(root in path.parents for root in self.app.allowed_roots()) or path.suffix != ".vcd":
            return self.fail(HTTPStatus.FORBIDDEN, "VCD must be inside the repository or a scan root")
        signals = [name for name in query.get("signals", "").split(",") if name]
        self.send_json(ingest.parse_vcd(path, signals))

    def lab_status(self, query: dict) -> None:
        try:
            import serial  # noqa: F401  (optional dependency, probed only)
            link = None
        except ImportError:
            link = "pyserial is not installed in the dashboard's Python; run: python -m pip install pyserial"
        images = [summarize(r) for r in self.app.records()
                  if any(item.get("role") == "bitstream" for item in r.get("artifacts") or [])]
        self.send_json({
            "ports": golden.serial_ports(), "link_unavailable": link,
            "protocol": str(self.app.repo / "docs" / "TRANSPORT.md"), "lab_guide": str(self.app.repo / "docs" / "FIRST_LAB.md"),
            "images": images,
            "workloads": sorted(path.name for path in (self.app.research / "workloads").glob("*.json"))
            if (self.app.research / "workloads").is_dir() else [],
        })

    def lab_workload(self, query: dict) -> None:
        name = Path(query.get("name", "")).name
        self.send_json(json_file(self.app.research / "workloads" / name))

    def lab_frames(self, query: dict) -> None:
        """The exact bytes a run would send, from the repository codec. No port is opened."""
        from fpga.frames import encode_batch, frame
        content = self.body().get("content")
        check = golden.validate_workload(content)
        if not check["valid"]:
            return self.send_json({"valid": False, "errors": check["errors"]})
        ops = content["operations"]
        batches = []
        for start in range(0, len(ops), hardware.BATCH):
            frames = [f.hex(" ") for f in encode_batch({**content, "operations": ops[start:start + hardware.BATCH]})]
            batches.append({"first": start, "load": frames, "run": frame(hardware.RUN, 0).hex(" ")})
        self.send_json({"valid": True, "reset": frame(hardware.RESET, 0).hex(" "), "batches": batches,
                        "note": "Sequence numbers are reassigned per session when sent."})

    def lab_run(self, query: dict) -> None:
        data = self.body()
        content, port_name = data.get("content"), str(data.get("port") or "")
        clock = float(data.get("clock_mhz") or 0)
        basis = str(data.get("clock_basis") or "").strip()
        if not port_name or clock <= 0 or not basis:
            raise ValueError("choose a port, and record the core clock in MHz and how it was established")
        implementation = next((r for r in self.app.records() if r["id"] == data.get("implementation")), None)
        expected = int(str(data["build_id"]), 16) if data.get("build_id") else None
        text = json.dumps(content, indent=2, sort_keys=True)
        digest = ingest.hashlib.sha256(text.encode()).hexdigest()
        port = hardware.open_port(port_name)
        try:
            try:
                result = hardware.run_workload(port, content, expected)
            except hardware.LinkError as exc:
                raise ValueError(str(exc)) from exc
        finally:
            port.close()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        directory = self.app.results / "incoming" / f"board-{stamp}"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "workload.json").write_text(text + "\n", encoding="utf-8")
        transcript = directory / "transcript.json"
        transcript.write_text(json.dumps({"port": port_name, "clock_mhz": clock, "clock_basis": basis,
                                          "result": result}, indent=2), encoding="utf-8")
        record = hardware.board_record(result, content, digest, clock, basis, str(transcript),
                                       ingest.file_sha256(transcript), implementation)
        self.app.store.add(record)
        self.send_json({"record": record["id"], "result": {key: value for key, value in result.items() if key != "reference"}})

    def lab_validate(self, query: dict) -> None:
        data = self.body()
        content, save = data.get("content"), bool(data.get("save"))
        result = golden.validate_workload(content)
        if save and result["valid"]:
            text = json.dumps(content, indent=2, sort_keys=True)
            digest = ingest.hashlib.sha256(text.encode()).hexdigest()
            name = re.sub(r"[^A-Za-z0-9._-]", "_", str(data.get("name") or "workload"))[:48]
            directory = self.app.research / "workloads"
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / f"{digest[:12]}-{name.removesuffix('.json')}.json"
            target.write_text(text + "\n", encoding="utf-8")
            result.update(saved_as=str(target), sha256=digest)
        self.send_json(result)

    # -- notebook
    def notebook(self, query: dict) -> None:
        directory = self.app.research / "notebook"
        items = [json_file(path) for path in directory.glob("*.json")] if directory.is_dir() else []
        self.send_json(sorted(items, key=lambda item: item.get("created_at", ""), reverse=True))

    def save_note(self, query: dict) -> None:
        data = self.body()
        if data.get("type") not in NOTE_TYPES:
            raise ValueError(f"type must be one of {', '.join(NOTE_TYPES)}")
        title = str(data.get("title") or "").strip()
        if not title:
            raise ValueError("a note needs a title")
        if data.get("state") not in HYPOTHESIS_STATES:
            raise ValueError("state must be open, supported, rejected or revised")
        directory = self.app.research / "notebook"
        directory.mkdir(parents=True, exist_ok=True)
        note_id = data.get("id") or f"note-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", note_id):
            raise ValueError("invalid note id")
        path = directory / f"{note_id}.json"
        previous = json_file(path) if path.exists() else {}
        links = [str(link) for link in data.get("links") or [] if str(link).strip()]
        note = {
            "id": note_id, "type": data["type"], "title": title, "body": str(data.get("body") or ""),
            "state": data.get("state") if data["type"] == "hypothesis" else None,
            "links": links, "tags": [str(tag) for tag in data.get("tags") or []],
            "created_at": previous.get("created_at") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "commit": previous.get("commit") or runner.git(self.app.repo, "rev-parse", "HEAD"),
        }
        path.write_text(json.dumps(note, indent=2) + "\n", encoding="utf-8")
        self.send_json(note)


ROUTES = [
    (r"/api/status", "GET", Handler.status),
    (r"/api/records", "GET", Handler.list_records),
    (r"/api/records/([A-Za-z0-9._-]+)", "GET", Handler.get_record),
    (r"/api/records/([A-Za-z0-9._-]+)/artifacts", "GET", Handler.check_artifacts),
    (r"/api/fields", "GET", Handler.fields),
    (r"/api/datasets/perf_area", "GET", Handler.perf_area),
    (r"/api/compare", "POST", Handler.compare_records),
    (r"/api/ingest", "POST", Handler.do_ingest),
    (r"/api/import", "POST", Handler.import_runs),
    (r"/api/file", "GET", Handler.raw_file),
    (r"/api/architecture", "GET", Handler.architecture),
    (r"/api/templates", "GET", Handler.templates),
    (r"/api/experiments", "GET", Handler.experiments),
    (r"/api/experiments", "POST", Handler.save_experiment),
    (r"/api/experiments/([A-Za-z0-9._-]+)/launch", "POST", Handler.launch),
    (r"/api/jobs", "GET", Handler.jobs),
    (r"/api/jobs", "POST", Handler.submit_job),
    (r"/api/jobs/([A-Za-z0-9._-]+)/log", "GET", Handler.job_log),
    (r"/api/jobs/([A-Za-z0-9._-]+)/cancel", "POST", Handler.cancel_job),
    (r"/api/golden/vectors", "GET", Handler.vectors),
    (r"/api/golden/manifest", "GET", Handler.manifest),
    (r"/api/golden/timeline", "GET", Handler.timeline),
    (r"/api/waveforms", "GET", Handler.waveforms),
    (r"/api/vcd", "GET", Handler.vcd),
    (r"/api/lab", "GET", Handler.lab_status),
    (r"/api/lab/validate", "POST", Handler.lab_validate),
    (r"/api/lab/workload", "GET", Handler.lab_workload),
    (r"/api/lab/frames", "POST", Handler.lab_frames),
    (r"/api/lab/run", "POST", Handler.lab_run),
    (r"/api/notebook", "GET", Handler.notebook),
    (r"/api/notebook", "POST", Handler.save_note),
]


def serve(port: int = 8765, scan: bool = True) -> None:
    app = App()
    if scan:
        summary = app.ingest()
        print(f"ingested {summary['added']} new records ({summary['unchanged']} unchanged, "
              f"{summary['duplicates']} duplicates, {len(summary['errors'])} errors)")
        for error in summary["errors"][:10]:
            print("  ", error)
    Handler.app = app
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"NEXUS dashboard on http://127.0.0.1:{port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
