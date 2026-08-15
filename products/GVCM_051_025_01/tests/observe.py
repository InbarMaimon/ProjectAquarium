"""Threads that watch the Listener's output file while a run is in progress.

Every observer here depends on the Listener running with flush=True: without it
the file's tail is invisible and the observer stalls silently.

No observer decides that a run is over. An observer detects, reports, and
exits; the scheduler owns the run.
"""
import time

import numpy as np

from .frames import (
    FRAME_SIZE,
    check, _find_phase_f, _last_aligned,
)

# --- Fault observer -----------------------------------------------------------
def observe(path, stop, frame_size=FRAME_SIZE, period=10.0):
    """Observe a file at regular times."""
    faults = []
    with open(path, 'rb') as f:
        # Get file-frame offset:
        phase = None
        while phase is None and not stop.is_set():
            time.sleep(period)
            phase = _find_phase_f(f, frame_size)
        if phase is None:
            return faults
        # Observe last frames of file:
        while not stop.is_set():
            time.sleep(period)
            chunk = _last_aligned(f, frame_size, phase)
            if chunk is None:
                continue
            fault = check(chunk, frame_size)
            if fault:
                faults.append(fault)
    return faults
