SIM = verilator
TOPLEVEL_LANG = verilog
TARGET ?= alu
BUILD_ROOT ?= sim_build
export PYTHONPATH := $(abspath ../tests/execution):$(abspath ..)$(if $(PYTHONPATH),:$(PYTHONPATH))

ifeq ($(TARGET),alu)
WIDTH ?= 8
VERILOG_SOURCES = $(abspath ../rtl/execution/alu_slice.sv)
COCOTB_TOPLEVEL = alu_slice
COCOTB_TEST_MODULES = test_alu_slice
SIM_BUILD = $(BUILD_ROOT)/width_$(WIDTH)
VERILATOR_FLAGS = -GWIDTH=$(WIDTH)
else ifeq ($(TARGET),lane)
SLICE_WIDTH ?= 8
SLICES ?= 4
export SLICE_WIDTH SLICES
VERILOG_SOURCES = $(abspath ../rtl/execution/partitionable_lane.sv)
COCOTB_TOPLEVEL = partitionable_lane
COCOTB_TEST_MODULES = test_partitionable_lane
SIM_BUILD = $(BUILD_ROOT)/lane_$(SLICE_WIDTH)_$(SLICES)
VERILATOR_FLAGS = -GSLICE_WIDTH=$(SLICE_WIDTH) -GSLICES=$(SLICES)
else ifeq ($(TARGET),tiles)
VERILOG_SOURCES = $(abspath ../rtl/execution/mac_tiles.sv)
COCOTB_TOPLEVEL = mac_tiles
COCOTB_TEST_MODULES = test_tiles
SIM_BUILD = $(BUILD_ROOT)/tiles
else ifeq ($(TARGET),backend)
MODE ?= 0
LANES ?= 2
SLICE_WIDTH ?= 8
FIXED_SLICES ?= 2
THREADS ?= 8
ISSUE_DEPTH ?= 8
RESULT_DEPTH ?= 8
INPUT_PORTS ?= 2
OUTPUT_PORTS ?= 2
TAG_WIDTH ?= 16
CONFIG_PARAMETERS = MODE LANES SLICE_WIDTH FIXED_SLICES THREADS ISSUE_DEPTH RESULT_DEPTH INPUT_PORTS OUTPUT_PORTS TAG_WIDTH
export $(CONFIG_PARAMETERS)
VERILOG_SOURCES = $(addprefix $(abspath ../rtl/execution)/,nexus_ops.sv alu_slice.sv partitionable_lane.sv nexus_allocator.sv nexus_backend.sv)
COCOTB_TOPLEVEL = nexus_backend
COCOTB_TEST_MODULES = test_nexus_backend
SIM_BUILD = $(BUILD_ROOT)/backend$(foreach p,$(CONFIG_PARAMETERS),_$($(p)))
# foreach inserts spaces, so join the parameter values into one build directory.
empty :=
space := $(empty) $(empty)
SIM_BUILD := $(subst $(space),,$(SIM_BUILD))
VERILATOR_FLAGS = $(foreach p,$(CONFIG_PARAMETERS),-G$(p)=$($(p)))
CUSTOM_SIM_DEPS += $(abspath ../models/nexus.py ../benchmarks/backend.py)
else
$(error Unknown TARGET '$(TARGET)'. Use alu, lane, or backend)
endif

COCOTB_RESULTS_FILE = $(SIM_BUILD)/results.xml
VERILATOR_FLAGS += -Wall
COMPILE_ARGS += $(VERILATOR_FLAGS)
CUSTOM_COMPILE_DEPS += Makefile
CUSTOM_SIM_DEPS += $(abspath ../tests/execution/$(COCOTB_TEST_MODULES).py)

include $(shell cocotb-config --makefiles)/Makefile.sim

.PHONY: lint
lint:
	verilator --lint-only --top-module $(COCOTB_TOPLEVEL) $(VERILATOR_FLAGS) $(VERILOG_SOURCES)
