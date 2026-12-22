# NEXUS — Agent instructions

Read `docs/ARCHITECTURE.md` and any existing approved design records before changing RTL. If they conflict, surface the conflict rather than silently changing the architecture.

The human is learning hardware design and owns architectural decisions. Implement the current requested component, make sensible local coding choices, and explain any meaningful tradeoffs. Do not expand scope or implement later components unprompted. Keep changes small, readable and parameterizable; avoid speculative abstractions and dependencies.

## Implementation priorities and independent review

- Optimize the existing design for the Basys 3 (Artix-7 XC7A35T) first. After FPGA optimization and review, the later goal is an ASIC flow from RTL through GDSII, including SRAM macro selection and physical signoff. Keep ASIC work deferred.
- Work on independent FPGA blocks concurrently. Assign different agents to write RTL and verification for each block. Derive expected behavior from the approved contract independently of the implementation.
- Before anyone moves to a new block, another agent must review each block's RTL, tests and evidence. Record the reviewed revisions, findings and decision. Resolve findings and repeat review after changes. Keep unverified candidates experimental.
- Require correctness first. Rank correct candidates by useful sustained throughput through drain, then timing, then area. Match workloads, interfaces, stalls and measurement boundaries. Distinguish modeled cycles from measured rates. Check routed setup and hold before claiming a usable clock. Record LUTs, FFs, BRAMs and DSPs.
- Keep [the SVG architecture overview](docs/architecture.html), affected block pages and [review log](docs/blocks/results.html) current with each implementation or experiment. Explain the decision, alternatives, costs and evidence. Keep proposed connections distinct from tested paths and show where dynamic allocation wins, ties or loses.
- Teach each block with a visual example. Trace real bit fields, values and clock edges in plain language before discussing hardware tradeoffs.
- Keep all NEXUS work under the original Nexus directory. Use its ignored fpga/build/worktrees/ for additional checkouts, local sim_build/ or fpga/build/ for test outputs and local-backups/ for private backups. Exclude local-backups/ from its own backup inputs. Never create sibling test or backup directories under Hardware.
- The first FPGA CPU uses eight threads, two fetch paths, one instruction in flight per thread, no speculation, 16 KiB shared data RAM and a separate MAC lab. Start with 4 KiB instruction RAM, per-thread start addresses, EBREAK for per-thread stop and an explicit fault mask.

## Toolchain and workflow

- For autonomous MAC research, start with [the experiment index](docs/experiments/MAC.md) and [the specification](docs/SPECIFICATION.md). Preserve tag `basys-b5-verified-20261219`. Keep candidate RTL on named branches until the evidence supports adoption. Discuss changes to the architecture contract, hardware requirements or research scope with the owner.
- Record source revision, workload identity, tool settings, raw artifact hashes, failed runs and decisions. Compare like evidence and timing boundaries. Keep machine-specific reports in backed-up build directories. Use the existing dashboard without requiring hwflow.
- Checkpoint and push scoped changes incrementally. Keep private application notes under ignored `career/` and include them only in local backups.

- SystemVerilog synthesizable RTL; portable inference preferred over vendor-specific primitives unless justified by measured results.
- Verilator 5.040 and cocotb 2.0.1; existing Python venv: `~/.venvs/nexus`.
- Vivado for synthesis, implementation, timing and Basys 3 board deployment. Do not claim measurements that were not run.
- Inspect the existing repository first. Follow its layout and build conventions; if none exist, use `rtl/`, `tests/`, `sim/`, `models/`, `docs/`, `benchmarks/`, and `fpga/` as needed. Do not create unused infrastructure.
- Verify the requested component with independent mathematical or architectural Python reference models, directed edge cases, reproducibly seeded randomized tests and parameter coverage where applicable. Exhaust small spaces when practical. For combinational outputs, allow settling before sampling.
- Run lint and relevant tests; fix meaningful warnings rather than hiding them. Ensure parameter changes rebuild or use distinct simulation outputs.
- For the initial ALU slice, cover all opcodes, both carry inputs, arithmetic overflow/underflow and no-borrow semantics, bitwise carry independence and reserved opcodes. Exercise widths 1, 4, 8, 16 and 32, including exhaustive small-width cases and at least 1,000 random vectors per supported opcode at default width.
- Keep architectural decisions documented; only change approved decisions with human agreement. No fixed schedule.

After a task, report changed files, key hardware choices, test commands and actual results, meaningful concerns and anything unverified. Be concise. Stop at the requested component for review.
