# NEXUS research dashboard

Local-only research console over this repository's results. It uses the Python
standard library and a build-free browser frontend with vendored Observable Plot
and d3 (ISC).

```
python -m dashboard            # http://127.0.0.1:8765/
python -m dashboard --no-scan  # skip ingestion at startup
```

- **Records** are immutable JSON files in `results/records/`. They are ingested
  from `fpga/build`, `sim/sim_build`, `results/incoming` and `results/jobs`. Add
  more roots in `config.local.json` with `extra_scan_roots`. Delete the folder to
  rebuild it from the raw artifacts.
- **Research data** is kept in `research/`: notebook entries, experiment
  definitions and saved lab workloads.
- **Jobs** run fixed templates only (`runner.py`): cycle model, Verilator/cocotb
  through WSL, Vivado and hwflow. Each template takes validated parameters, never
  a shell string.
- **Hardware lab** needs `pyserial` for the live UART link
  (`python -m pip install pyserial`). Validation and frame preview work without it.
- **Security**: the server binds to 127.0.0.1 and answers only loopback `Host`
  headers. POSTs require an `X-Nexus: 1` header. The file endpoint is limited to
  the repository and the scan roots.

Tests: `python -m unittest tests.test_dashboard` and
`node --test dashboard/web/test/charts.test.mjs`.
