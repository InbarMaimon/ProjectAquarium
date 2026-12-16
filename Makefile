STUB_VERSION := 1.27.0.post1

.PHONY: stubs
stubs:
	rm -rf firmware/stubs
	uv pip install micropython-rp2-stubs==$(STUB_VERSION) --target firmware/stubs
	@test -d firmware/stubs/stdlib || { echo "ERROR: stdlib/ missing"; exit 1; }

################################################################################
# := assigns a new value to variable regardless of precedent state.
# ?= assigns a new value to variable only if not assigned already.

# KEEP UPDATED: access constants for the official source files (e.g. .svd)
SDK_TAG		?= 2.1.1
CHIP		?= rp2350
PERIPHS		?= ADC DMA PWM IO_BANK0 PADS_BANK0 RESETS CLOCKS XOSC
SVD_FILE	?= RP2350.svd

# I/O paths:
SDK_RAW		:= https://raw.githubusercontent.com/raspberrypi/pico-sdk/$(SDK_TAG)/src/$(CHIP)/hardware_regs
CACHE		:= .cache/pico-sdk/$(SDK_TAG)
REGS_DIR	:= aquarium/pico2w
GEN			:= aquarium/tools/svd2consts.py

# Output file names:
REGS := $(REGS_DIR)/$(CHIP)_regs.py \
		$(REGS_DIR)/$(CHIP)_addressmap.py \
		$(REGS_DIR)/$(CHIP)_dreq.py

# Task names:
.PHONY: regs regs-clean

# Task: build files
regs: $(REGS)

## Download files:
$(CACHE)/$(SVD_FILE):
	@mkdir -p $(@D)
	curl -fsSL -o $@ $(SDK_RAW)/$(shell echo $(CHIP) | tr a-z A-Z).svd

$(CACHE)/%.h:
	@mkdir -p $(@D)
	curl -fsSL -o $@ $(SDK_RAW)/include/hardware/regs/$*.h

## Translate to python:
$(REGS_DIR)/$(CHIP)_regs.py: $(GEN) $(CACHE)/$(SVD_FILE)
	python3 $(GEN) $(CACHE)/$(SVD_FILE) -p $(PERIPHS) -o $@

$(REGS_DIR)/$(CHIP)_addressmap.py: $(GEN) $(CACHE)/addressmap.h
	python3 $(GEN) $(CACHE)/addressmap.h -o $@

$(REGS_DIR)/$(CHIP)_dreq.py: $(GEN) $(CACHE)/dreq.h
	python3 $(GEN) $(CACHE)/dreq.h -o $@

# Task: delete files
regs-clean:
	rm -f $(REGS)