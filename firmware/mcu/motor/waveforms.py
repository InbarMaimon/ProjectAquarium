"""Waveform functions for Motor.set_wave.

Device-side. Copy to the board as firmware/motor/waveforms.py.
Host prompts import it as `from motor import waveforms as wfm`.

A waveform is a pure function of one argument:

    f(dt_ms) -> duty **offset** in percent

dt_ms is milliseconds since the wave was first serviced, i.e. since loop entry,
not since construction. The offset is relative to the setpoint Motor captured
when the wave was armed, so a waveform never knows or needs its own centre —
which is what lets a task be chosen before its setpoint is.

No gating, no clock, no state beyond the closure: Motor owns the wall clock,
the phase origin, the clamp and the ticks_ms return contract. These are called
from inside ping_pong_loop, so they must not print, allocate heavily, or raise.
"""
from math import sin, pi


def hold():
    """No motion. Streaming at a fixed duty."""
    def f(dt_ms):
        return 0.0
    return f


def sine(amp, cycle_ms):
    """Symmetric oscillation, amplitude in percent, period in ms.

    Phase 0 is the setpoint and the first half-cycle rises, so the wave is
    continuous with the approach and pulls away from stiction first.
    """
    if amp < 0:
        raise ValueError("amp must be non-negative")
    if cycle_ms <= 0:
        raise ValueError("cycle_ms must be positive")
    w = 2.0 * pi / cycle_ms

    def f(dt_ms):
        return amp * sin(w * dt_ms)
    return f


def ramp(rate_pct_s):
    """Linear climb from the setpoint, percent per second.

    Supersedes the Ramp class: rate is measured against the wall clock from
    loop entry, so a late service shifts one sample instead of accumulating
    into a slope error the way Ramp's step-per-service does.
    """
    k = rate_pct_s / 1000.0

    def f(dt_ms):
        return k * dt_ms
    return f
