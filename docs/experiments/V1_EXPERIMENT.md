# V1 queue and logic experiments · 20 December 2026
> **Correction, 2026-12-21.** Packing-mode synthesis and routes before the allocator
> fix built lanes with no operands. Treat their LUT and timing figures as invalid.
> See the [review log](../blocks/results.html#allocator-bug). Cycle counts are unaffected.


[Documents](../README.md) · [V1 control](V1_BACKEND.md)

Source 55c7e699d4cded7beca07f8c975cb76d90f6717d. No change to the default
architecture, MAC sources or verified release. The independent experiments
below should not be added together.

## Logic candidates

| Branch and commit | Change | Evidence and decision |
|---|---|---|
| research/alu-share 21f08e8 | Use opcode bit zero to invert B. Only arithmetic consumes the sum. | At width eight 16 LUT5 became LUT3, still 25 total LUTs. No area win. |
| research/allocator-area faaf66b | Compare lane one occupancy to lane zero in parallel with first fit eligibility. | Standalone 332 → 315 LUTs, 25 CARRY4 unchanged. Longest topological path 26 → 24 cells. Retain for full route evaluation. |
| research/backend-queues d845989 | An unissued entry only moves toward the head and by at most the number of result slots. Only visible results release busy bits. | Whole backend estimated logic cells 8,024 → 8,200. Reject for area. |
| research/v1-combined 3c8a1c5 | All three changes together | Whole backend 8,326 estimated logic cells. Reject for area. |

The initial screen preceded the [ALU and allocator routes](../blocks/results.html).
ALU lint, cocotb and combinational equivalence
passed for widths 1, 4, 8, 16, 32 and 65. The isolated Yosys 0.9 synth_xilinx
comparison required equivalent syntax conversion on both inputs after parser
and ABC path failures. Allocator default equivalence passed 126/126, lint
and four backend tests passed. See the ALU and allocator commits for raw
hashes and settings. Allocator used Yosys f144d5186 with read_slang and
synth_xilinx -family xc7 -noiopad. Do not compare counts between cuts.

Queue logic passed lint and 40/40 backend tests across ten configurations.
Combined default passed lint and 4/4 tests. Whole-backend Yosys 0.71+230
read_slang used nexus_ops, alu_slice, partitionable_lane, nexus_allocator,
nexus_backend in that order with default parameters. After
`synth_xilinx -family xc7 -top nexus_backend -flatten` and
`stat -tech xilinx`, LUT1–6 totals were 9,182 / 9,346 / 9,378 respectively
for control, queue and combined. All mapped 2,126 FDRE and 313 CARRY4.
Fewer possible RTL connections did not translate into fewer mapped cells.

## Queue capacity on unmodified RTL

Best-fit, eight threads, two inputs and two outputs, one shifter.
Use the [manifest](../../benchmarks/v1_manifest.json) seed 0x4E45585553 and
2,048 operations per workload. For each of its seven names run
`python -m benchmarks.backend --workload NAME --issue-depth D --result-depth D --stall-every S`
for D in {8,4,2} and S in {0,3}. The experiment called workload(), workload_sha256()
and run() directly, checking both hashes and retired count. All 42 passed.
Each cell shows drained cycles / ingress stall cycles. "Periodic" deasserts ready every third
cycle. Six workloads (narrow8, narrow16, full32, mixed, fragmentation, dependent) gave the
same pair.

| Traffic | Depth 8 | Depth 4 | Depth 2 |
|---|---:|---:|---:|
| Six, ready | 1026 / 0 | 1026 / 0 | 1026 / 0 |
| Shift, ready | 1241 / 0 | 1256 / 456 | 1357 / 662 |
| Six, periodic | 1538 / 0 | 1538 / 0 | 1538 / 511 |
| Shift, periodic | 1543 / 0 | 1555 / 382 | 1697 / 1025 |

Depth two passed
Verilator lint and 4/4 cocotb tests with the commands in the guide.

Vivado 2026.1 in a fresh directory under fpga/build, four threads, xc7a35tcpg236-1,
10 ns, out of context. Reproduce using

    vivado -mode batch -nojournal -source ../../implement_backend.tcl -tclargs . 0 2 route ISSUE_DEPTH 2 RESULT_DEPTH 2

Zero routing errors. 1,321 LUTs, 1,234 registers and 258 CARRY4.
Setup WNS −0.513 ns from issue length to result value, with 53 failing endpoints.
Worst hold −0.317 ns from input B to issue queue, 1,135 failing endpoints.
Vivado Route 35-198 warns of partial port routing without partition pin locations.
Register-to-register minimum slack +0.110 ns. Retain the interface violations
until integration provides realistic constraints. Lowering frequency alone
does not fix hold. The depth-eight comparator is the prior fit-limit row
in V1_BACKEND.md. No new depth-eight route or board run was performed.

Opening route.dcp and running `phys_opt_design -directive AggressiveExplore`
with four threads improved setup WNS to −0.188 ns (35 failing endpoints)
at 1,332 LUTs, 1,234 FFs and 258 CARRY4 with zero routing errors. Hold
did not change. Both internal checks used report_timing -delay_type min
-from [all_registers] -to [all_registers]. Keep depth two as an area
candidate pending timing closure and review of the shift workload cost.

## SHA-256 fingerprints

Local Vivado and simulation files under fpga/build/v1-q2-55c7e69.
Yosys logs under the backend worktree in fpga/build/queue55.

    C179E184F897301CA5E29A296BF4F97C24CC88F0278B3645BD5E16F31A412A0A  drc_route.rpt
    A723DD750FAEFBA53FB0600AF0C32EDB3302354BB79B0326768B0EB16722B840  internal_hold.rpt
    6F6F973812E866468BBC198C30780BF37116A4C82C8A0D870241F21A1F923CB9  internal_hold_phys.rpt
    8F5058C024C0A8FC31A39C3B70D55E064F52FFFDB072C6AF6F830E1793105D1D  paths_route.rpt
    4E4386B673EB50A8CDC0F67BAAC4F594FE50295000AC78FCBC043B6716C4725B  route_status.rpt
    90ECE0ED6F12BEE67DA88D7DE4D4F1DFB78C2B11CC9840E62AD5CCE364A6B6B4  status_phys.rpt
    6B54B7A93B118C9FDC7BCED4E7D865D93768FC6402BD556112467C35A910790C  timing_phys.rpt
    6F0D5381D996757F61A8055A425102242D95F71649888382392FAFEA1873EDF6  timing_route.rpt
    ED01CDB627AF8DFA87EA01D6172C8A799E3EBEF16634A0C5FFFFA35F70CE8E86  timing_synth.rpt
    D0BF2DEB259D33726BCC169A4EAEBA4B45D3DD3CDD00F19BE2D1D01F38AEB24D  utilization_phys.rpt
    F3B12A987DFD2190ED0E45732218EE0EC5DAA1237BD20018CBF246143DF708A8  utilization_route.rpt
    C9D8D73C32E51965C8D92086460970539E3E32BF829081DD6F7D744BC55E9460  utilization_synth.rpt
    B5D2FE7E21470653E333F0495DCCB6000B223638C9892B99B0C34B61A5285B13  clockInfo.txt
    7BF7AE7E2DE92F8E6D9F55F7D7639CA88E1212C024B1D5255975EC4E5D591CDF  console.txt
    2AF2CA42101D3EEEEC27D3043077BA3D1ACC9AA3B27C84225B0714CA03F27C4E  lint.txt
    093BD877A734069DEDCA6CB10370F2BCF27612C44B3562B9664C47E665CD7765  model.txt
    C474E2DA8555855E3EF7491387DED75EDA5685EB6CCFF6B1510CF70B5137E04B  phys-console.txt
    4E610EEC0EA7AEFC508B09EA93F4B1331BF4AA24559045D795295E88CB99D60F  summary.txt
    99AEC6676AFC084CEAE1105AD3C01C110C1D316F82B1AD8A3189BA6534DE5BB2  test.txt
    9E7385C46536B1303277AFFB8F473D679241550E38C0C4F411028BFD51E50A8E  phys.tcl
    6BB43AB743D0A015554E79D3B75DA89180432826B09AB2CCD8D01F93A3B0FE8F  base.log
    7593F969D16B51ABCD06024D9B6079C7203222B62663C7E79311AAE66CF37BFB  new.log
    F02BA6E2E6FC850F93E34FCD357EA66AD0F19CD07CB72FC43D006439F980AC62  combined.log

## Follow-up at f43fa1e · 20 December

The source diff from 55c7e69 to f43fa1e is documentation only. Repeated
the same default Vivado route with ISSUE_DEPTH 4 RESULT_DEPTH 4. Backend
lint and four cocotb tests passed with those overrides. No routing errors.
The path from issue slot 1 length bit 1 to result slot 1 value bit 26
spent 12.295 ns in routing out of 16.125 ns total data delay.

| Default route | LUT | FF | CARRY4 | Setup ns | Hold ns |
|---|---:|---:|---:|---:|---:|
| Depth 2 | 1321 | 1234 | 258 | −0.513 | −0.317 |
| Depth 4 | 3080 | 1527 | 260 | −6.130 | −0.317 |

Depth four recovers 101 cycles on the ready shift workload. Depth two
needs a frequency ratio of 1357/1256 = 1.0804 to tie it on that workload.
Depth four costs 2.33× as many LUTs. Prefer depth two for the next timing
experiment. No achieved throughput follows from failing routes.

### Basys 3 repeatability check

COM6, 115200 8N1. The first python -m fpga.test_board timed out at RESET
with 0/18 bytes. Checked Nexus.runs/impl_1/basys_mac.bit against the
[B5 manifest](../../results/evidence/b5-20261219/manifest.json) and reloaded
that exact image through JTAG into volatile configuration. DONE=1. No
flash write. The original timeout cause remains unknown. The same test
then passed (build 1, 19 × 35 = 665, four parallel products, NEXT and RESET).

Replayed the nine JSON files excluding manifest.json in filename order
from results/evidence/b5-20261219. Each starts with RESET. Wrote each
result.transcript tx frame, compared the 18-byte response byte for byte
with rx and decoded command and sequence. All 830 matched, including
390 GET and 25 RUN responses. No board claim for nexus_backend.

| B5 trace | Completions | RUN cycles |
|---|---:|---:|
| chain | 32 | 34 |
| narrow | 32 | 10 |
| mixed | 32 | 29 |
| signed | 6 | 6 |
| wide | 32 | 34 |
| matmul4-int4-ijk / ikj | 64 each | 56 / 20 |
| matmul4-mixed-ijk / ikj | 64 each | 68 / 32 |

Local SHA-256 under fpga/build/v1-q4-f43fa1e

    EF2C944F9FD7B9AC951A30F8B68006A826ADF41D1847C3CC109815A7F1750FD0  drc_route.rpt
    3A9673942E829E29309634368259AB075B00089CA3CD1CF770DEB11CD1BB9840  paths_route.rpt
    79A8CB7BFF28FE7CF6F690E332CB576925270D939C82F9D40AB98DFD0EBC8374  route_status.rpt
    8102FC137D5902B26CBC5F6F9150A70A3007545F2C14DD19E84E83FBFADBFD92  timing_route.rpt
    59D05E999AC28F3B85797E98507835655DB36AFB73DF0E9BE108432F908EBF00  timing_synth.rpt
    070E294F7946B8B0FFDE1488558DC52182DCBB40EAAC611BE51D5050F59815EA  utilization_route.rpt
    5BB6E1D0B222C30D97AEF473FB4E7675D637F8C1F32B6CD0D77E79BE57641F16  utilization_synth.rpt
    699211D672974FDD8422016934D16BF0334E414F5763272B3CEBA2E02ED6A1D5  board-retest.txt
    B9F369CAEDFC48390E3485E64C23502F035BAA048CAAC89A88DB610690FEB8B8  board.txt
    72ABD785464AE91D69D088C911DF86DAB7BCC7C6C04321E09E829F0BC5EA0BAA  clockInfo.txt
    D04883A031D8397CC284165450827ACB00CBE6EACD9EC291AB8A6C0ECAC9B8A4  console.txt
    1921F3F4540EB39CD62049B9671386E44615F7D3DF2BED37AA9B720EC46B6010  lint.txt
    E2114B4EF56ECEC2187E2FADC4C75FA776EF431576427EFF63D86E5275B98815  program.txt
    A0BEC6DAEF334ABABAED2411085807282BA1F3CB3865B21F7ADD6B9C854A3CEA  summary.txt
    F354772FBDD51519A10087F5908C6CB8B666F0062B5A35A46EF39B64E30B5F3C  test.txt
    764959E577B31F94DCE41731C09FA6BF05620E03CBF8688DD97E6976FFD18AC2  tight_setup_hold_pins.txt
    6E2DD1CB3063393846B6DDD90EBE1CD5F72143C3A4EC062847F11C4431A0F095  replay.jsonl

### Alternate depth-two placement

Reopened the original 55c7e69 depth-two synthesis checkpoint with Vivado
2026.1 and four threads. Ran opt_design, place_design -directive Explore,
phys_opt_design -directive AggressiveExplore and route_design -directive Explore.
Zero routing errors. 1,482 LUTs, 1,237 FFs, 258 CARRY4. Setup −0.210 ns,
overall hold −0.314 ns, internal hold +0.110 ns. Compared with the earlier
post-route optimization this used 150 more LUTs and missed setup by another
0.022 ns. Reject this strategy for area. Neither run closed timing.

Local SHA-256 under fpga/build/v1-q2-place-f43fa1e

    E0111A2BE6C786C43619F787B05DD500026AF1D762A445458CC62D5330F238AF  internal_hold.rpt
    4610A7913E622E6D31B7CEC1666B7197BE76B33E9EF383FCDE5D4BF63F0EB5BD  internal_setup.rpt
    2703C2E655A5DC85BFCB038C2468B449E7B1D2E8816FB69C33FECAF407EABB77  status_route.rpt
    8B67CF970B168D0BA4CA9DBDB226C87A9B8D9CAC7B682FEE4093AD7014F76FBB  timing_route.rpt
    89D929F8D8D62395D00C8EF5162173EFE96F0246A50EF6C2C01564870AB8FEDE  utilization_route.rpt
    AFE8FFB81AB16C1A87B80D744E5529CA22501CB92E8FBF36B6B57FEBA310F879  place.tcl
    5152A3EC4B811300F835F2E02F6302D26DF64CAF235D2FC55F3DE92039653282  synth.dcp

## Independent ALU and allocator review · 21 December 2026

[Matched route table and decisions](../blocks/results.html) · [Interactive allocator](../blocks/allocator.html)

Vivado 2026.1, xc7a35tcpg236-1, four threads, standalone nexus_backend,
default counters, 10 ns clock and zero input/output delays. Use a fresh
directory for each run. From each candidate source checkout run
`vivado -mode batch -source fpga/implement_backend.tcl -tclargs OUTPUT MODE 2 route ISSUE_DEPTH D RESULT_DEPTH D`
with the corresponding output directory, mode and depth below.

| Candidate | Control | Mode | D | WNS ns | WHS ns | LUT | FF | Decision |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 21f08e8 | 423ec08 | 2 | 2 | +0.359 | −0.317 | 987 | 1257 | Retain original scalar ALU |
| faaf66b | 55c7e69 | 0 | 2 | −0.513 | −0.317 | 1321 | 1234 | Tie |
| faaf66b | f43fa1e | 0 | 4 | −5.752 | −0.317 | 3067 | 1528 | Research only |

The archived controls share execution RTL, Tcl and XDC. Both candidates
preserve the operation schedule. The ALU loses 0.222 ns setup margin.
The allocator gains 0.378 ns at depth four but still fails setup.
All three routes have zero nets with routing errors, zero BRAM and zero
DSPs. Each has partial port routing warnings and a CFGBVS-1 warning about
missing configuration voltage properties. All fail overall hold. No
hardware deployment, frequency sweep or physical throughput claim.

Independent verification commit a14c599 on research/wave-test uses the
same individual RTL files as the two candidates. Run `make -C sim lint sim`
with WIDTH set to 1, 4, 8, 16, 32 or 65, or with TARGET=allocator,
LANES set to 1, 2 or 3 and BEST_FIT set to 0 or 1. All 12 passed.
Two preliminary shell quoting failures preceded simulation. Allocator
coverage includes all four-request lengths 0 through 4 with 0 through 4
credits plus 1,024 random cases per configuration (seed 0xA110C).

On each candidate use `make -C sim TARGET=backend lint sim MODE=M ISSUE_DEPTH=D RESULT_DEPTH=D`
with its table values and a distinct BUILD_ROOT. All three passed lint
and 4/4 cocotb tests. In the arithmetic/backpressure test 3,167 operations
retired in 4,021 cycles at depth two and 3,979 at depth four. The
four-entry model replay never distinguished the two policies. The
standalone allocator includes lengths 2, 3, 1, 2 with four credits to
distinguish them. No change to the default RTL.

Local report SHA-256 values

    d116e90d0f5f69192e18baa3793f4f97b8555ab206a5368a6bd080c110aa5aa5  fpga/build/wave-21f08e8/summary.txt
    8d0d28e6ea6fd94d3c9f0fcbe16627dec95a220eb0e5bd9bcc44b37a1e343286  fpga/build/wave-21f08e8/timing_route.rpt
    847e8fd37385c8065c7ea948a33e0a80d8e2b704f3c754a25a7a05aa19df5e4b  fpga/build/wave-21f08e8/utilization_route.rpt
    a6e2893cfbb4bdebfad947591533bd2608114ff30085d833eee7fc35fa88e631  fpga/build/wave-21f08e8/paths_route.rpt
    11d8fa55855fd52c663f468f4e2ae778abe20ac7d74b1187c4d44e771520a2c0  fpga/build/wave-21f08e8/route_status.rpt
    179731f6b30e7f569a501b04da32531e4eb4fda3b9dbd2abc7e50820b863f8e9  fpga/build/wave-21f08e8/drc_route.rpt
    4effa6f87863aa27a8240eb58cb33f5fd72a3560829e2bebd4ad2f7986fcac7d  fpga/build/wave-21f08e8/vivado.log
    4e610eec0ea7aefc508b09ea93f4b1331bf4aa24559045d795295e88cb99d60f  fpga/build/wave-faaf66b/summary.txt
    2be7f5e8e8280abb67f79b7e0cfb6bb4388bee83b759b74ac1cd8e86f4f0fd11  fpga/build/wave-faaf66b/timing_route.rpt
    0554a209a0ad23d48a4bacab0225243560ba9c7a6474946dc23de7508a32e4c3  fpga/build/wave-faaf66b/utilization_route.rpt
    fb185859051e4b96464961c9121da747739d0b746e81e4db946acba9bf8e7092  fpga/build/wave-faaf66b/paths_route.rpt
    4e4386b673eb50a8cdc0f67baac4f594fe50295000ac78fcbc043b6716c4725b  fpga/build/wave-faaf66b/route_status.rpt
    dacc43ad9a2617d7f1f5277b02ee6467502519a54f4c5ebfa8327873b4fd4ee0  fpga/build/wave-faaf66b/drc_route.rpt
    6b28dbc97ea2e9de422a68695a3a7290f6a4f6b9ef3f92c0eb433266d0f8d47a  fpga/build/wave-faaf66b/vivado.log
    31fad66cd9e02003b5ec246846cfabeea6bde18a95dcdc0fcf7c2387c020981d  fpga/build/wave-q4-faaf66b/summary.txt
    6de018102d271099bd8ad32ecbc7537342e21b3ec54f0b1f13c76d8b67883adf  fpga/build/wave-q4-faaf66b/timing_route.rpt
    100dd745a089f468272aed5f351bc83ea4ec8d68268a37dba606621aead607d9  fpga/build/wave-q4-faaf66b/utilization_route.rpt
    1cf05c4a8ea546cdc9a54be7288e90a9543d852ab884a46b558cea14324e63c2  fpga/build/wave-q4-faaf66b/paths_route.rpt
    3b848da9001dfb71b5081ddff287f19db88c2d8eba3229e4ee9caddf39e25a94  fpga/build/wave-q4-faaf66b/route_status.rpt
    6ac59d9358c03cfd6d7b838658c996dec7c3a2f52cb5a5f4e7715d3c8e0f147b  fpga/build/wave-q4-faaf66b/drc_route.rpt
    a5a98eab50131afeecb80978817f0efdcb1b3f886f6b2356a5d758cf9c87743d  fpga/build/wave-q4-faaf66b/vivado.log
