import os
from os.path import join as join_path

from aquarium.pico2w.rp2350_addressmap import SPI0_BASE

from firmware.mcu.comm import config as comm
from firmware.mcu.adc import config as adc
from firmware.mcu.cdc import config as cdc

SB_PATH = os.path.expanduser(join_path("~", "ProjectAquarium", "data_raw", "aquarium", "sandbox"))

SB_LOG_PATH = join_path(SB_PATH, "test")
LOG_NAME    = "aquarium"
SB_DATA_PATH= join_path(SB_PATH, "test")

TS_FMT = "%Y%m%d_%H%M%S"    # timestamp format
