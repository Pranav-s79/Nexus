# V1 queue and logic experiments · 20 December 2026

[Project guide](project-guide.html) · [V1 control](V1_BACKEND.md)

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

No candidate above was routed. ALU lint, cocotb and combinational equivalence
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
Use the [manifest](../benchmarks/v1_manifest.json) seed 0x4E45585553 and
2,048 operations per workload. For each of its seven names run
`python -m benchmarks.backend --workload NAME --issue-depth D --result-depth D --stall-every S`
for D in {8,4,2} and S in {0,3}. The experiment called workload(), workload_sha256()
and run() directly, checking both hashes and retired count. All 42 passed.
See [cycle and stall table](project-guide.html#measure). Depth two passed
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
