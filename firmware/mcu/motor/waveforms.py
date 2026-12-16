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
from math import sin, pi, inf


class Waveform:
    def __init__(self, f, params, label):
        self._wf    = f
        self.params = params
        self.label  = label

    def __call__(self, dt_ms):
        return self._wf(dt_ms)

def hold(duty):
    """No motion. Streaming at a fixed duty."""
    def f(dt_ms):
        return duty

    return Waveform(f=f, params={"duty": duty}, label="hold")


def sine(av, amp, cycle_ms):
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
        return av + amp * sin(w * dt_ms)

    return Waveform(
        f=f,
        params={"av": av, "amp": amp, "cycle_ms": cycle_ms},
        label="sine"
        )


def ramp(dpms, di=0.0, target=inf):
    """Linear climb from a setpoint to a target, percent per second.

    Rate is measured against the wall clock from
    loop entry, so a late service shifts one sample instead of accumulating
    into a slope error the way Ramp's step-per-service does.

    Args:
        dps (float):    duty per second.
        di  (float):    initial duty
    """
    def f(dt_ms):
        val = di + dpms * dt_ms
        if val < target:
            return val
        else:
            return target

    return Waveform(
        f=f,
        params={"dpms": dpms, "di": di, "target": target},
        label="ramp"
        )
