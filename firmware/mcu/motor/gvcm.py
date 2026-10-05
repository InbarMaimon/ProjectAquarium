import time
import math

import machine as mcn
from machine import Pin, PWM

# --- Constants ----------------------------------------------------------------
# Pins
PIN_PWM   = 0   # GP0 → 810-01 PWM input
PIN_DIR   = 1   # GP1 → 810-01 DIR input
PIN_RESET = 2   # GP2 → 810-01 RESET input (HIGH = run, LOW = disabled)

# PWM configuration
PWM_FREQ_HZ = 20_000   # 20 kHz — inaudible, within driver spec

# Default motion parameters
DEF_DUTY_PERCENT    = 0.0   # Start at 0%; increase via serial once enabled
DUTY_CEILING        = 12.0  # hard cap; 24 V continuous limit
DEF_PUSH            = True  # 1 = OUTA→OUTB; pushes outward

# Ramp defaults
RAMP_STEP_PCT   = 0.02      # duty increment per tick
RAMP_PERIOD_MS  = 50        # wall-clock interval between increments

# Waveform defaults
UPDATE_PERIOD_MS= 2

# Shutdown
SHUTDOWN_DDU    = 0.1       # duty decrement per shutdown tick
SHUTDOWN_DT     = 0.1       # seconds between them

# --- Functions ----------------------------------------------------------------
# Helpers
def _duty_u16(percent: float) -> int:
    """Convert 0-100 % to 0-65535 for machine.PWM.duty_u16()."""
    return int(max(0.0, min(100.0, percent)) / 100.0 * 65535)

class Motor:
    """Owns the pins, the duty state, and the armed waveform.

    One instance per session: a second construction double-claims GP0-GP2.
    The instance outlives every segment of a run, which is why the waveform
    lives here rather than in a separate object — arming is `set_wave`, the
    `op` handed to ping_pong_loop is always `mtr.drive`, and the loop prompt
    no longer changes between segments.
    """

    def __init__(self,
                duty=DEF_DUTY_PERCENT,
                direction=DEF_PUSH,
                ceiling=DUTY_CEILING, floor=0.0,
                freq=PWM_FREQ_HZ
                ) -> None:

        if not (floor <= duty <= ceiling):
            raise ValueError(f"Initial duty {duty} outside [{floor}, {ceiling}].")

        # Wiring:
        self.pwm = PWM(Pin(PIN_PWM))
        self.dir_pin   = Pin(PIN_DIR,   Pin.OUT)
        self.reset_pin = Pin(PIN_RESET, Pin.OUT)

        self.enabled:int    = False
        self.ceiling:float  = ceiling
        self.floor:float    = floor
        self.duty:float     = duty
        self.dir:int        = direction

        # Wave state. See set_wave.
        self.wave           = None      # f(dt_ms) -> duty offset, or None
        self.wave_period_ms = RAMP_PERIOD_MS
        self.setpoint:float = duty      # the offset's origin
        self.wn:int         = 0         # services performed
        self._wt0           = None      # first service
        self._wt            = None      # last service

        # Disable motor
        self.reset_pin.value(False)

        # Set direction
        self.dir_pin.value(direction)

        # Set initial duty
        self.pwm.freq(freq)
        self.pwm.duty_u16(_duty_u16(self.duty))

    # -- duty ------------------------------------------------------------------
    def graceful_shutdown(self, ddu=SHUTDOWN_DDU, dt=SHUTDOWN_DT):
        self.wave = None
        while self.duty > ddu:
            self.duty -= ddu
            self.pwm.duty_u16(_duty_u16(self.duty))
            time.sleep(dt)

    def enable(self):
        self.reset_pin.value(True)
        self.enabled = True

    def disable(self):
        self.graceful_shutdown()
        self.pwm.duty_u16(0)
        self.reset_pin.value(False)
        self.duty = 0.0
        self.enabled = False

    def set_duty(self, duty:float):
        """Clamped duty write. Returns the value actually applied."""
        if duty > self.ceiling:
            duty = self.ceiling
        elif duty < self.floor:
            duty = self.floor
        self.pwm.duty_u16(_duty_u16(duty))
        self.duty = duty
        return duty

    def set_dir(self, dir) -> None:
        self.dir_pin(dir)
        self.dir = dir

    def apply_state(self):
        """Push current state to hardware."""
        self.dir_pin.value(self.dir)
        self.pwm.duty_u16(_duty_u16(self.duty)) if self.enabled else self.graceful_shutdown()
        # RESET pin: HIGH = driver active, LOW = driver disabled
        self.reset_pin.value(1 if self.enabled else 0)

    def approach(self, target, step=None, period_ms=RAMP_PERIOD_MS):
        """Walk the duty to `target`. Returns what was applied.

        Blocking, and therefore **prompt-side only** — never inside
        ping_pong_loop. step=None or 0 jumps in one write.
        """
        if not step or step <= 0:
            return self.set_duty(target)
        up = target > self.duty
        while (self.duty < target) if up else (self.duty > target):
            nxt = self.duty + step if up else self.duty - step
            if (nxt > target) if up else (nxt < target):
                nxt = target
            self.set_duty(nxt)
            time.sleep_ms(period_ms)
        return self.duty

    # -- wave ------------------------------------------------------------------
    def set_wave(self, wave=None, period_ms=RAMP_PERIOD_MS, setpoint=None):
        """Arm a waveform and reset its phase. wave=None disarms.

        `setpoint` is the offset's origin and defaults to the current duty, so
        the usual order is approach first, arm second. Call this at the prompt
        between loop entries, never during one.
        """
        self.wave = wave
        self.wave_period_ms = period_ms
        self.setpoint = self.duty if setpoint is None else setpoint
        self.wn = 0
        self._wt0 = None
        self._wt = None
        return self.setpoint

    def wave_elapsed_ms(self):
        """First service to last, in ms. None if never serviced."""
        if self._wt0 is None:
            return None
        return time.ticks_diff(self._wt, self._wt0)

    def drive(self):
        """The `op` for ping_pong_loop. Zero-argument, returns ticks_ms always.

        Gates on the wall clock: the loop's cadence is the segment interval, so
        this is called far more often than the wave should be updated, and any
        service faster than wave_period_ms returns without touching the PWM.

        Phase runs from the first service, so t=0 is loop entry, and a late
        service shifts one sample rather than accumulating into a frequency
        error.

        Never raises: an exception here leaves ping_pong_loop through its
        finally and kills the rest of the paste block. Note the divergence from
        Ramp, which does raise on a disabled motor.
        """
        now = time.ticks_ms()
        if self.wave is None:
            return now
        if self._wt0 is None:
            self._wt0 = now
        elif time.ticks_diff(now, self._wt) < self.wave_period_ms:
            return now
        self._wt = now
        self.set_duty(self.setpoint + self.wave(time.ticks_diff(now, self._wt0)))
        self.wn += 1
        return now


class Ramp:
    """Linear duty ramp.

    Superseded by waveforms.ramp + Motor.set_wave; kept because scheduler's
    ramp_test still constructs it. Its step-per-service pacing makes lateness
    cumulative, which waveforms.ramp does not.
    """

    def __init__(self, motor:Motor, step=RAMP_STEP_PCT, period_ms=RAMP_PERIOD_MS):
        self.motor  = motor
        self.step = step
        self.period = period_ms
        self._t     = time.ticks_ms()

    def get_starttime(self):
        return self._t

    def __call__(self):
        if not self.motor.enabled:
            raise RuntimeError("ramp stepped on a disabled motor")
        now = time.ticks_ms()
        if time.ticks_diff(now, self._t) < self.period:
            return now
        self._t = now
        self.motor.set_duty(self.motor.duty + self.step)
        return now
