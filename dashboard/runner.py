"""Experiment orchestration: command templates, parameter sweeps and a local job queue.

Each job runs one real project command (cycle model, Verilator/cocotb via WSL, Vivado, hwflow) in
its own output directory, records provenance at launch, and ingests what the tool wrote. The
command line is stored verbatim so every result can be reproduced by hand.
"""

from __future__ import annotations

import itertools
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from dashboard import ingest
from dashboard.records import RTL_DEFAULTS, Store

WORKLOADS = ("narrow8", "narrow16", "full32", "mixed", "fragmentation", "shift", "dependent")
MAX_SWEEP_JOBS = 512


@dataclass(frozen=True)
class Param:
    name: str
    kind: str  # int | choice | text
    default: object
    choices: tuple = ()
    minimum: int | None = None
    maximum: int | None = None
    help: str = ""

    def check(self, value: object) -> object:
        if self.kind == "int":
            if isinstance(value, str) and value.strip().lstrip("-").isdigit():
                value = int(value)
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"{self.name} must be an integer")
            if (self.minimum is not None and value < self.minimum) or (self.maximum is not None and value > self.maximum):
                raise ValueError(f"{self.name} must be within {self.minimum}..{self.maximum}")
        elif self.kind == "choice":
            value = next((choice for choice in self.choices if str(choice) == str(value)), value)
            if value not in self.choices:
                raise ValueError(f"{self.name} must be one of {', '.join(map(str, self.choices))}")
        else:
            if not isinstance(value, str) or not value or any(c in value for c in " \t\n;&|<>$`\"'\\"):
                raise ValueError(f"{self.name} must be a single word without shell characters")
        return value


def backend_params(include_policy: bool) -> list[Param]:
    params = [
        Param("lanes", "int", 2, minimum=1, maximum=8),
        Param("slice_width", "choice", 8, choices=(1, 2, 4, 8, 16, 32)),
        Param("threads", "int", 8, minimum=1, maximum=64),
        Param("issue_depth", "int", 8, minimum=1, maximum=64),
        Param("result_depth", "int", 8, minimum=1, maximum=64),
        Param("input_ports", "int", 2, minimum=1, maximum=16),
        Param("output_ports", "int", 2, minimum=1, maximum=16),
    ]
    if include_policy:
        params += [Param("queue_policy", "choice", "bypass", choices=("bypass", "strict"),
                         help="strict = head-of-line blocking (model only, no RTL equivalent)"),
                   Param("shift_units", "int", 1, minimum=1, maximum=4, help="model only; RTL has one shifter")]
    return params


@dataclass(frozen=True)
class Template:
    name: str
    label: str
    description: str
    evidence: str
    params: tuple[Param, ...]
    requires: str | None = None  # setting that must be available: vivado | wsl | hwflow

    def normalize(self, values: dict) -> dict:
        known = {param.name: param for param in self.params}
        unknown = set(values) - set(known)
        if unknown:
            raise ValueError(f"unknown parameters for {self.name}: {', '.join(sorted(unknown))}")
        return {name: param.check(values.get(name, param.default)) for name, param in known.items()}

    def describe(self) -> dict:
        return {"name": self.name, "label": self.label, "description": self.description, "evidence": self.evidence,
                "requires": self.requires,
                "params": [{"name": p.name, "kind": p.kind, "default": p.default, "choices": list(p.choices),
                            "minimum": p.minimum, "maximum": p.maximum, "help": p.help} for p in self.params]}


TEMPLATES = {template.name: template for template in (
    Template("cycle-model", "Cycle model benchmark",
             "python -m benchmarks.backend on one workload, or the full V1 suite. Simulated cycles; no clock.",
             "simulated", (
                 Param("workload", "choice", "mixed", choices=(*WORKLOADS, "suite"),
                       help="suite = every V1 workload × six modes × matched and wide ports"),
                 Param("mode", "choice", "best_fit", choices=("best_fit", "first_fit", "scalar", "fixed")),
                 Param("fixed_slices", "int", 2, minimum=1, maximum=32),
                 *backend_params(include_policy=True),
                 Param("operations", "int", 2048, minimum=1, maximum=1_000_000),
                 Param("seed", "int", 0x4E45585553, minimum=0),
                 Param("stall_every", "int", 0, minimum=0, maximum=1000,
                       help="deassert out_ready every N cycles (0 = never, 1 is invalid)"),
             )),
    Template("rtl-sim", "Verilator + cocotb simulation",
             "make -C sim for one RTL configuration in WSL, with lint. Optional VCD tracing.",
             "simulated", (
                 Param("target", "choice", "backend", choices=("alu", "lane", "backend", "tiles", "mac", "lab")),
                 Param("mac_mode", "choice", 5, choices=(2, 3, 4, 5, 6, 7),
                       help="mac target: 2 B2, 3 B3, 4 B4, 5 B5, 6 B3b, 7 B4d"),
                 Param("contexts", "int", 32, minimum=1, maximum=64, help="mac target only"),
                 Param("width", "int", 8, minimum=1, maximum=128, help="alu target only"),
                 Param("slices", "int", 4, minimum=1, maximum=32, help="lane target only"),
                 Param("mode", "choice", 0, choices=(0, 1, 2, 3)),
                 Param("fixed_slices", "int", 2, minimum=1, maximum=32),
                 *backend_params(include_policy=False),
                 Param("tag_width", "int", 16, minimum=1, maximum=32),
                 Param("trace", "choice", 0, choices=(0, 1), help="1 = write a VCD waveform"),
             ), requires="wsl"),
    Template("rtl-regression", "Full RTL regression",
             "bash sim/regression.sh in WSL: unit tests, lint and every simulated configuration.",
             "simulated", (), requires="wsl"),
    Template("mac-model", "MAC C-model suite",
             "python -m benchmarks.mac in WSL (gcc): every MAC workload × B2–B5 configuration, one record each.",
             "simulated", (), requires="wsl"),
    Template("vivado-mac-board", "Vivado MAC board image",
             "fpga/mac_board.tcl on a frozen snapshot: routed basys_mac with timing checks and a bitstream. "
             "Programming the board stays a manual Hardware Manager step.",
             "estimated", (Param("build_id", "text", "00000000", help="eight lowercase hex digits written into the image"),),
             requires="vivado"),
    Template("vivado-ooc", "Vivado out-of-context build",
             "fpga/implement_backend.tcl on a frozen RTL snapshot: synthesis and optionally place and route.",
             "synthesized / estimated", (
                 Param("mode", "choice", 0, choices=(0, 1, 2, 3), help="0 best-fit, 1 first-fit, 2 scalar, 3 fixed"),
                 Param("fixed_slices", "int", 2, minimum=1, maximum=4),
                 Param("phase", "choice", "route", choices=("synth", "route")),
                 *backend_params(include_policy=False),
                 Param("tag_width", "int", 16, minimum=1, maximum=32),
             ), requires="vivado"),
    Template("hwflow", "hwflow stage or policy",
             "Run a registered hwflow project stage or policy; its result records are ingested.",
             "per stage", (
                 Param("command", "choice", "run", choices=("run", "flow")),
                 Param("name", "text", "lint", help="stage (run) or policy (flow) name"),
                 Param("project", "text", "nexus", help="registered hwflow project name"),
             ), requires="hwflow"),
)}


def expand(template: Template, fixed: dict, sweep: dict) -> list[dict]:
    """Cartesian product of the sweep values over the fixed values, each normalized and validated."""
    names = list(sweep)
    for name in names:
        if not isinstance(sweep[name], list) or not sweep[name]:
            raise ValueError(f"sweep values for {name} must be a nonempty list")
        if name in fixed:
            raise ValueError(f"{name} is both fixed and swept")
    count = 1
    for name in names:
        count *= len(sweep[name])
    if count > MAX_SWEEP_JOBS:
        raise ValueError(f"sweep expands to {count} jobs; the limit is {MAX_SWEEP_JOBS}")
    points = []
    for combination in itertools.product(*(sweep[name] for name in names)):
        points.append(template.normalize({**fixed, **dict(zip(names, combination))}))
    return points


# ---------------------------------------------------------------- provenance

def git(repo: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def provenance(repo: Path) -> dict:
    status = git(repo, "status", "--porcelain", "--", "rtl", "models", "benchmarks", "fpga", "sim", "tests")
    return {
        "commit": git(repo, "rev-parse", "HEAD"),
        "dirty": None if status is None else bool(status),
        "rtl_sha256": ingest.tree_sha256(repo / "rtl"),
        "model_sha256": ingest.tree_sha256(repo / "models", (".py",)),
        "constraints_sha256": ingest.file_sha256(repo / "fpga" / "backend_clock.xdc")
        if (repo / "fpga" / "backend_clock.xdc").exists() else None,
        "host": {"os": platform.system(), "release": platform.release(), "python": platform.python_version()},
    }


def wsl_path(path: Path) -> str:
    """C:\\a\\b -> /mnt/c/a/b; posix paths pass through."""
    text = str(path.resolve())
    if len(text) > 2 and text[1] == ":":
        return f"/mnt/{text[0].lower()}{text[2:]}".replace("\\", "/")
    return text


# ---------------------------------------------------------------- jobs

@dataclass
class Job:
    id: str
    template: str
    params: dict
    experiment: str | None
    status: str = "queued"  # queued running passed failed cancelled error interrupted
    command: list[str] = field(default_factory=list)
    created_at: str = ""
    started_at: str | None = None
    ended_at: str | None = None
    returncode: int | None = None
    provenance: dict = field(default_factory=dict)
    records: list[str] = field(default_factory=list)
    ingest_errors: list[str] = field(default_factory=list)
    message: str | None = None


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Runner:
    def __init__(self, repo: Path, jobs_dir: Path, store: Store, settings: dict) -> None:
        self.repo, self.jobs_dir, self.store, self.settings = repo, jobs_dir, store, settings
        self.jobs: dict[str, Job] = {}
        self.processes: dict[str, subprocess.Popen] = {}
        self.queue: list[str] = []
        self.lock = threading.Lock()
        self.wake = threading.Condition(self.lock)
        self._load()
        workers = max(1, int(settings.get("max_parallel_jobs", 1)))
        for _ in range(workers):
            threading.Thread(target=self._worker, daemon=True).start()

    # -- persistence
    def _load(self) -> None:
        for path in sorted(self.jobs_dir.glob("*/job.json")) if self.jobs_dir.is_dir() else []:
            data = json.loads(path.read_text(encoding="utf-8"))
            job = Job(**data)
            if job.status in ("queued", "running"):
                job.status, job.message = "interrupted", "dashboard stopped before the job finished"
                self._save(job)
            self.jobs[job.id] = job

    def _save(self, job: Job) -> None:
        directory = self.jobs_dir / job.id
        directory.mkdir(parents=True, exist_ok=True)
        temporary = directory / "job.json.tmp"
        temporary.write_text(json.dumps(job.__dict__, indent=2), encoding="utf-8")
        temporary.replace(directory / "job.json")

    def directory(self, job_id: str) -> Path:
        return self.jobs_dir / job_id

    # -- availability
    def available(self, requirement: str | None) -> tuple[bool, str]:
        if requirement is None:
            return True, "ok"
        if requirement == "vivado":
            vivado = self.settings.get("vivado")
            ok = bool(vivado) and (Path(vivado).exists() or shutil.which(vivado) is not None)
            return ok, vivado if ok else f"Vivado not found at {vivado!r}; set 'vivado' in dashboard/config.local.json"
        if requirement == "wsl":
            if os.name == "posix":
                return shutil.which("bash") is not None, "native bash"
            return shutil.which("wsl.exe") is not None, "wsl.exe" if shutil.which("wsl.exe") else "wsl.exe not found"
        if requirement == "hwflow":
            command = self.settings.get("hwflow", "hwflow")
            return shutil.which(command) is not None, command if shutil.which(command) else f"{command} not on PATH"
        return False, f"unknown requirement {requirement}"

    # -- submission
    def submit(self, template_name: str, params: dict, experiment: str | None = None) -> Job:
        template = TEMPLATES.get(template_name)
        if template is None:
            raise ValueError(f"unknown template {template_name}")
        ok, reason = self.available(template.requires)
        if not ok:
            raise ValueError(reason)
        params = template.normalize(params)
        job = Job(id=f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}", template=template_name,
                  params=params, experiment=experiment, created_at=now())
        job.command = self.command(job)
        with self.lock:
            self.jobs[job.id] = job
            self._save(job)
            self.queue.append(job.id)
            self.wake.notify()
        return job

    def cancel(self, job_id: str) -> Job:
        with self.lock:
            job = self.jobs[job_id]
            if job.status == "queued":
                self.queue.remove(job_id)
                job.status, job.ended_at = "cancelled", now()
                self._save(job)
            elif job.status == "running" and job_id in self.processes:
                job.message = "cancellation requested"
                kill_tree(self.processes[job_id])
        return job

    # -- command construction
    def command(self, job: Job) -> list[str]:
        p, out = job.params, self.directory(job.id)
        if job.template == "cycle-model":
            argv = [sys.executable, "-m", "benchmarks.backend"]
            if p["workload"] == "suite":
                argv.append("--suite")
            else:
                argv += ["--workload", p["workload"], "--mode", p["mode"]]
            for name in ("fixed_slices", "lanes", "slice_width", "threads", "issue_depth", "result_depth",
                         "input_ports", "output_ports", "shift_units", "operations", "seed", "stall_every"):
                argv += [f"--{name.replace('_', '-')}", str(p[name])]
            return argv + ["--queue-policy", p["queue_policy"]]
        if job.template in ("rtl-sim", "rtl-regression"):
            venv = self.settings.get("wsl_venv", "~/.venvs/nexus")
            build = f"$HOME/.cache/nexus/dashboard/{job.id}"
            output = wsl_path(out / "sim")
            if job.template == "rtl-sim":
                make = [f"TARGET={p['target']}", f"BUILD_ROOT={build}"]
                if p["target"] == "alu":
                    make.append(f"WIDTH={p['width']}")
                elif p["target"] == "mac":
                    make += [f"MODE={p['mac_mode']}", f"CONTEXTS={p['contexts']}"]
                elif p["target"] in ("tiles", "lab"):
                    pass
                elif p["target"] == "lane":
                    make += [f"SLICE_WIDTH={p['slice_width']}", f"SLICES={p['slices']}"]
                else:
                    make += [f"{name.upper()}={p[name]}" for name in RTL_DEFAULTS]
                trace = " VERILATOR_TRACE=1" if p["trace"] else ""
                body = (f"make -C sim lint {' '.join(make)} && make -C sim {' '.join(make)}{trace}; rc=$?; "
                        f"[ -f sim/dump.vcd ] && mkdir -p {output}/waves && mv sim/dump.vcd {output}/waves/dump.vcd; ")
            else:
                body = f"BUILD_ROOT={build} bash sim/regression.sh; rc=$?; "
            script = (f"source {venv}/bin/activate && cd {wsl_path(self.repo)} && "
                      "echo \"tool: verilator $(verilator --version)\" && echo \"tool: cocotb $(cocotb-config --version)\" && "
                      f"{body}for d in {build}/*/; do n=$(basename \"$d\"); [ -f \"$d/results.xml\" ] && "
                      f"mkdir -p {output}/$n && cp \"$d/results.xml\" {output}/$n/; done; "
                      f"[ -d {output}/waves ] && for d in {output}/*/; do [ -f \"$d/results.xml\" ] && "
                      f"mv {output}/waves/dump.vcd \"$d/\" && break; done; rm -rf {build}; exit $rc")
            if os.name == "posix":
                return ["bash", "-lc", script]
            return ["wsl.exe", "-d", self.settings.get("wsl_distro", "Ubuntu-22.04"), "-e", "bash", "-lc", script]
        if job.template == "mac-model":
            venv = self.settings.get("wsl_venv", "~/.venvs/nexus")
            script = f"source {venv}/bin/activate && cd {wsl_path(self.repo)} && python -m benchmarks.mac {wsl_path(out / 'mac')}"
            if os.name == "posix":
                return ["bash", "-lc", script]
            return ["wsl.exe", "-d", self.settings.get("wsl_distro", "Ubuntu-22.04"), "-e", "bash", "-lc", script]
        if job.template == "vivado-mac-board":
            if not re.fullmatch(r"[0-9a-f]{8}", p["build_id"]):
                raise ValueError("build_id must be eight lowercase hex digits")
            return [self.settings["vivado"], "-mode", "batch", "-nojournal", "-log", "build.log",
                    "-source", "source/fpga/mac_board.tcl", "-tclargs", "build", p["build_id"]]
        if job.template == "vivado-ooc":
            overrides = []
            for name in ("lanes", "slice_width", "threads", "issue_depth", "result_depth", "input_ports",
                         "output_ports", "tag_width"):
                if p[name] != RTL_DEFAULTS[name]:
                    overrides += [name.upper(), str(p[name])]
            return [self.settings["vivado"], "-mode", "batch", "-nojournal", "-log", f"{p['phase']}.log",
                    "-source", "source/fpga/implement_backend.tcl", "-tclargs", ".", str(p["mode"]),
                    str(p["fixed_slices"]), p["phase"], *overrides]
        if job.template == "hwflow":
            return [self.settings.get("hwflow", "hwflow"), p["command"], p["name"], "--project", p["project"]]
        raise ValueError(job.template)

    # -- execution
    def _worker(self) -> None:
        while True:
            with self.lock:
                while not self.queue:
                    self.wake.wait()
                job = self.jobs[self.queue.pop(0)]
                job.status, job.started_at = "running", now()
                self._save(job)
            try:
                self._run(job)
            except Exception as exc:  # keep the worker alive; the job shows the failure
                job.status, job.message = "error", f"{type(exc).__name__}: {exc}"
            job.ended_at = now()
            with self.lock:
                self.processes.pop(job.id, None)
                self._save(job)

    def _run(self, job: Job) -> None:
        out = self.directory(job.id)
        out.mkdir(parents=True, exist_ok=True)
        job.provenance = provenance(self.repo)
        cwd = self.repo
        if job.template in ("vivado-ooc", "vivado-mac-board"):
            # Freeze the inputs: the Tcl flows resolve RTL and constraints relative to their own copy.
            snapshot = out / "source"
            shutil.copytree(self.repo / "rtl", snapshot / "rtl")
            (snapshot / "fpga").mkdir(parents=True)
            names = (("implement_backend.tcl", "backend_clock.xdc") if job.template == "vivado-ooc"
                     else ("mac_board.tcl", "mac_board.xdc"))
            for name in names:
                shutil.copy2(self.repo / "fpga" / name, snapshot / "fpga" / name)
            cwd = out
        self._save(job)
        stdout_path = out / ("benchmark.json" if job.template == "cycle-model" else "log.txt")
        with stdout_path.open("wb") as stdout, (out / "stderr.txt").open("wb") as stderr:
            process = subprocess.Popen(job.command, cwd=cwd, stdout=stdout,
                                       stderr=stderr if job.template == "cycle-model" else subprocess.STDOUT,
                                       start_new_session=os.name == "posix")
            with self.lock:
                self.processes[job.id] = process
            job.returncode = process.wait()
        cancelled = job.message == "cancellation requested"
        job.status = "cancelled" if cancelled else ("passed" if job.returncode == 0 else "failed")
        if not cancelled:
            self._ingest(job, out)

    def _ingest(self, job: Job, out: Path) -> None:
        extra = {"job": job.id, "experiment": job.experiment, "command": job.command,
                 "commit": job.provenance.get("commit"), "dirty": job.provenance.get("dirty"),
                 "started_at": job.started_at, "host": job.provenance.get("host")}
        records: list[dict] = []
        if job.template == "cycle-model" and job.returncode == 0:
            data = json.loads((out / "benchmark.json").read_text(encoding="utf-8"))
            extra["tools"] = {"python": job.provenance["host"]["python"]}
            extra["model_sha256"] = job.provenance.get("model_sha256")
            records = ingest.benchmark_records(data, out / "benchmark.json", extra)
        elif job.template in ("rtl-sim", "rtl-regression"):
            tools = {}
            log = (out / "log.txt").read_text(encoding="utf-8", errors="replace")
            for line in log.splitlines()[:5]:
                if line.startswith("tool: "):
                    name, _, version = line[6:].partition(" ")
                    tools[name] = version.strip()
            extra.update(tools=tools, rtl_sha256=job.provenance.get("rtl_sha256"))
            for path in sorted((out / "sim").rglob("results.xml")):
                records += ingest.junit_records(path, extra)
        elif job.template == "vivado-ooc":
            extra["constraints_sha256"] = job.provenance.get("constraints_sha256")
            records = ingest.vivado_records(out, out, extra)
        elif job.template == "vivado-mac-board" and (out / "build").is_dir():
            extra["build_id"] = job.params["build_id"]
            records = ingest.vivado_records(out / "build", out, extra)
        elif job.template == "mac-model" and (out / "mac").is_dir():
            for path in sorted((out / "mac").glob("*.json")):
                records += [dict(record, **{k: v for k, v in extra.items() if k not in record or record[k] is None})
                            for record in ingest.single_record(json.loads(path.read_text(encoding="utf-8")), path)]
        elif job.template == "hwflow":
            summary = ingest.scan([Path(home).expanduser() for home in self.settings.get("hwflow_homes", [])],
                                  self.store)
            job.ingest_errors = summary["errors"]
        for record in records:
            try:
                self.store.add(record)
                job.records.append(record["id"])
            except ValueError as exc:
                job.ingest_errors.append(str(exc))
        if job.status == "passed" and job.template != "hwflow" and not records:
            job.message = "command succeeded but produced no ingestible results"


def kill_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 10
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.2)
    if process.poll() is None:
        process.kill()


# ---------------------------------------------------------------- experiments

def save_experiment(directory: Path, data: dict, repo: Path) -> dict:
    """Validate and store an experiment definition. Definitions are edited until first launch."""
    template = TEMPLATES.get(data.get("template"))
    if template is None:
        raise ValueError("choose a known template")
    title = str(data.get("title") or "").strip()
    if not title:
        raise ValueError("an experiment needs a title")
    fixed, sweep = data.get("fixed") or {}, data.get("sweep") or {}
    points = expand(template, fixed, sweep)
    baseline = data.get("baseline") or None
    if baseline is not None:
        baseline = template.normalize({**fixed, **{key: value for key, value in baseline.items()}})
    experiment_id = data.get("id") or f"exp-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6]}"
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", experiment_id):
        raise ValueError("invalid experiment id")
    path = directory / f"{experiment_id}.json"
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if previous.get("launched_at"):
        raise ValueError("this experiment has been launched; its definition is frozen. Duplicate it instead.")
    experiment = {
        "id": experiment_id, "title": title, "template": template.name,
        "hypothesis": data.get("hypothesis") or "", "independent": list(sweep), "fixed": fixed, "sweep": sweep,
        "baseline": baseline, "primary_metric": data.get("primary_metric") or "ipc",
        "controlled": data.get("controlled") or None, "notes": data.get("notes") or "",
        "created_at": previous.get("created_at") or now(), "updated_at": now(),
        "points": len(points), "launched_at": None, "jobs": [],
    }
    directory.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(experiment, indent=2), encoding="utf-8")
    return experiment


def launch_experiment(directory: Path, experiment_id: str, runner: Runner) -> dict:
    path = directory / f"{experiment_id}.json"
    experiment = json.loads(path.read_text(encoding="utf-8"))
    if experiment.get("launched_at"):
        raise ValueError("already launched")
    template = TEMPLATES[experiment["template"]]
    points = expand(template, experiment["fixed"], experiment["sweep"])
    if experiment.get("baseline") and experiment["baseline"] not in points:
        points.insert(0, experiment["baseline"])
    jobs = [runner.submit(template.name, point, experiment_id).id for point in points]
    experiment.update(launched_at=now(), jobs=jobs, launch_provenance=provenance(runner.repo))
    path.write_text(json.dumps(experiment, indent=2), encoding="utf-8")
    return experiment
