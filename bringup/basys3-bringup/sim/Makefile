SIM = verilator
TOPLEVEL_LANG = verilog

VERILOG_SOURCES = $(abspath ../rtl/top.v)

COCOTB_TOPLEVEL = top
COCOTB_TEST_MODULES = test_switches

SIM_BUILD = $(HOME)/.cache/nexus/basys3

include $(shell cocotb-config --makefiles)/Makefile.sim