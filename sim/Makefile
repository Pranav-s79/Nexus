SIM = verilator
TOPLEVEL_LANG = verilog
TARGET ?= alu
BUILD_ROOT ?= sim_build
TEST_DIR = ../tests/execution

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
else ifeq ($(TARGET),lab)
DIV ?= 8
export DIV
VERILOG_SOURCES = $(addprefix $(abspath ../rtl)/,execution/mac_tiles.sv execution/nexus_mac.sv board/uart_frame.sv board/mac_lab.sv)
COCOTB_TOPLEVEL = mac_lab
COCOTB_TEST_MODULES = test_lab
SIM_BUILD = $(BUILD_ROOT)/lab_$(DIV)
VERILATOR_FLAGS = -GDIV=$(DIV)
else ifeq ($(TARGET),mac)
export MODE ?= 5
export CONTEXTS ?= 32
VERILOG_SOURCES = $(addprefix $(abspath ../rtl/execution)/,mac_tiles.sv nexus_mac.sv)
COCOTB_TOPLEVEL = nexus_mac
COCOTB_TEST_MODULES = test_mac
SIM_BUILD = $(BUILD_ROOT)/mac_$(MODE)_$(CONTEXTS)
VERILATOR_FLAGS = -GMODE=$(MODE) -GCONTEXTS=$(CONTEXTS)
export MAC_REF := $(abspath $(SIM_BUILD))/reference.so
CUSTOM_SIM_DEPS += $(MAC_REF)
else ifeq ($(TARGET),tiles)
VERILOG_SOURCES = $(abspath ../rtl/execution/mac_tiles.sv)
COCOTB_TOPLEVEL = mac_tiles
COCOTB_TEST_MODULES = test_tiles
SIM_BUILD = $(BUILD_ROOT)/tiles
else ifneq ($(filter imem dmem,$(TARGET)),)
TEST_DIR = ../tests/memory
export WORDS ?= $(if $(filter imem,$(TARGET)),1024,4096)
VERILOG_SOURCES = $(abspath ../rtl/memory/nexus_$(TARGET).sv)
COCOTB_TOPLEVEL = nexus_$(TARGET)
COCOTB_TEST_MODULES = test_$(TARGET)
SIM_BUILD = $(BUILD_ROOT)/$(TARGET)_$(WORDS)
VERILATOR_FLAGS = -GWORDS=$(WORDS)
else ifneq ($(filter cpu cpu_lab,$(TARGET)),)
TEST_DIR = ../tests/cpu
COCOTB_TEST_MODULES = test_$(TARGET)
VERILOG_SOURCES = $(addprefix $(abspath ../rtl/execution)/,nexus_ops.sv alu_slice.sv partitionable_lane.sv nexus_allocator.sv nexus_backend.sv)
VERILOG_SOURCES += $(addprefix $(abspath ../rtl/execution)/,mac_tiles.sv nexus_mac.sv)
VERILOG_SOURCES += $(abspath $(wildcard ../rtl/frontend/*.sv ../rtl/memory/*.sv ../rtl/cpu/*.sv))
ifeq ($(TARGET),cpu)
MODE ?= 0
QUEUE_DEPTH ?= 2
COCOTB_TOPLEVEL = nexus_cpu
SIM_BUILD = $(BUILD_ROOT)/cpu_$(MODE)_$(QUEUE_DEPTH)
VERILATOR_FLAGS = -GMODE=$(MODE) -GQUEUE_DEPTH=$(QUEUE_DEPTH)
else
export DIV ?= 8
VERILOG_SOURCES += $(addprefix $(abspath ../rtl/board)/,uart_frame.sv cpu_lab.sv)
COCOTB_TOPLEVEL = cpu_lab
SIM_BUILD = $(BUILD_ROOT)/cpu_lab_$(DIV)
CUSTOM_SIM_DEPS += $(abspath ../fpga/cpu_smoke.py ../fpga/frames.py ../benchmarks/cpu_dot.py ../benchmarks/digits.py ../benchmarks/draw_digit.py ../models/digits.py ../models/digits.npz)
VERILATOR_FLAGS = -GDIV=$(DIV)
endif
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
$(error Unknown TARGET '$(TARGET)'. Use alu, lane, backend, tiles, lab, mac, imem, dmem, cpu or cpu_lab)
endif

COCOTB_RESULTS_FILE = $(SIM_BUILD)/results.xml
VERILATOR_FLAGS += -Wall
COMPILE_ARGS += $(VERILATOR_FLAGS)
CUSTOM_COMPILE_DEPS += Makefile
export PYTHONPATH := $(abspath $(TEST_DIR)):$(abspath ..)$(if $(PYTHONPATH),:$(PYTHONPATH))
CUSTOM_SIM_DEPS += $(abspath $(TEST_DIR)/$(COCOTB_TEST_MODULES).py)

include $(shell cocotb-config --makefiles)/Makefile.sim

.PHONY: lint
lint:
	verilator --lint-only --top-module $(COCOTB_TOPLEVEL) $(VERILATOR_FLAGS) $(VERILOG_SOURCES)

ifeq ($(TARGET),mac)
$(MAC_REF): ../models/reference.c ../models/issue.c ../models/reference.h
	mkdir -p $(@D)
	gcc -std=c11 -shared -fPIC -Wall -Wextra -Werror $(filter %.c,$^) -o $@
endif
