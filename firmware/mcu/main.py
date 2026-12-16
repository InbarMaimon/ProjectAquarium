"""Session namespace.

MicroPython automatically runs boot.py then main.py at every reset, and they are
supposed to not run at no other time. boot.py has already called link.setup(),
so the data CDC interface exists and adc's import-time read of link.txbuf_size
is valid by the time this file runs.

This module only imports. It binds the names a session needs — at the REPL, and
therefore in the paste blocks the host sends over it.

The names bound here are the host's API in practice: every prompt built in
products/*/tests/scheduler.py assumes exactly these, so renaming or dropping one
breaks paste blocks at runtime, inside a paste block, where the traceback is
awkward to reach.
"""

import time
import _thread

import comm
from dma import dma
from adc import adc
import cdc
from cdc.pcap import get as get_pcap
import motor
import motor.multithreading as mtd
