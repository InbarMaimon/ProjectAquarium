import time
import math
import _thread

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
RAMP_STEP    = 50        # wall-clock interval between increments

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
    DEFAULTS = {
        "waveform": None,
        "init_duty":DEF_DUTY_PERCENT,
        "direction":DEF_PUSH,
        "ceiling":DUTY_CEILING,
        "floor":0.0,
        "freq":PWM_FREQ_HZ,
        "timeout":math.inf,
        "step_size":RAMP_STEP
        }
                    
    def __init__(self, **kw) -> None:

        for k in kw:
            if k not in self.DEFAULTS:
                raise TypeError(f"{k} is not a parameter of class {type(self).__name__}.")
            
        # Wiring:
        self.pwm = PWM(Pin(PIN_PWM))
        self.dir_pin   = Pin(PIN_DIR,   Pin.OUT)
        self.reset_pin = Pin(PIN_RESET, Pin.OUT)

        cfg = dict(self.DEFAULTS)
        cfg.update(kw)
        self.enabled:int    = False
        self.ceiling:float  = cfg["ceiling"]
        self.floor:float    = cfg["floor"]
        self.duty:float     = cfg["init_duty"]
        self.dir:int        = cfg["direction"]

        if not (self.floor <= self.duty <= self.ceiling):
            raise ValueError(
                f"Initial duty {self.duty} outside [{self.floor}, {self.ceiling}]."
                )

        # Wave state. See set_wave.
        self.wave           = cfg["waveform"]   # f(dt_ms) -> duty offset, or None
        self.step_size      = cfg["step_size"]
        self.setpoint:float = self.duty         # the offset's origin
        self.wn:int         = 0     # successful calls to drive
        self._wt0           = 0     # first call
        self._wt            = 0     # last call

        # Disable motor
        self.reset_pin.value(False)

        # Set direction
        self.dir_pin.value(self.dir)

        # Set initial duty
        self.pwm.freq(cfg["freq"])
        self.pwm.duty_u16(_duty_u16(self.duty))

        # Set global timeout for self.drive
        self.timeout:int= cfg["timeout"]
        self.t0         = time.ticks_ms()

    # -- report ----------------------------------------------------------------
    @classmethod
    def default_cfg(cls):
        """Returns default parameters without instantiating Motor."""
        return dict(cls.DEFAULTS)

    # -- duty ------------------------------------------------------------------
    def graceful_shutdown(self, ddu=SHUTDOWN_DDU, dt=SHUTDOWN_DT):
        self.wave = None
        try:
            while self.duty > ddu:
                self.duty -= ddu
                self.pwm.duty_u16(_duty_u16(self.duty))
                time.sleep(dt)
        except:
            raise RuntimeError("Could not gracefully shutdown motor. Duty stuck high.")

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
        """Clamped duty write.
        
        Args:
            duty:   in percents.

        Returns the value actually applied.
        """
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

    def approach(self, target, step=None, period_ms=RAMP_STEP):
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
    def set_wave(self, wave, setpoint=None):
        """Arm a waveform and reset its phase. wave=None disarms.

        `setpoint` is the offset's origin and defaults to the current duty, so
        the usual order is approach first, arm second. Call this at the prompt
        between loop entries, never during one.

        Args:
            wave:   A mathematical function
        """
        self.wave = wave
        self.setpoint = self.duty if setpoint is None else setpoint
        self.wn = 0
        self._wt0 = 0
        self._wt = 0
        return self.setpoint

    def wave_elapsed(self):
        """First service to last, in ms. None if never serviced."""
        return time.ticks_diff(self._wt, self._wt0)

    def drive(self):
        """Move duty one timestep forward along a predetermined waveform.

        Gates on the wall clock: the loop's cadence is the segment interval, so
        this is called far more often than the wave should be updated, and any
        service faster than wave_period_ms returns without touching the PWM.

        Phase runs from the first service, so t=0 is loop entry, and a late
        service shifts one sample rather than accumulating into a frequency
        error.

        Never raises: an exception here leaves ping_pong_loop through its
        finally and kills the rest of the paste block. Note the divergence from
        Ramp, which does raise on a disabled motor.
        
        Returns ticks_ms.
        """
        if time.ticks_diff(time.ticks_ms(), self.t0) > self.timeout:
            return self.duty
        now = time.ticks_ms()
        if self.wave is None:
            return self.duty
        if self._wt0 == 0:
            self._wt0 = now
        elif time.ticks_diff(now, self._wt) < self.step_size:
            return self.duty
        self._wt = now
        self.set_duty(self.setpoint + self.wave(time.ticks_diff(now, self._wt0)))
        # print("duty = ", self.pwm.duty_u16(), "\nenable = ", self.enabled)
        self.wn += 1
        return self.duty

class Ramp:
    """Linear duty ramp.

    Superseded by waveforms.ramp + Motor.set_wave; kept because scheduler's
    ramp_test still constructs it. Its step-per-service pacing makes lateness
    cumulative, which waveforms.ramp does not.
    """

    def __init__(self, motor:Motor, step=RAMP_STEP_PCT, period_ms=RAMP_STEP):
        self.motor  = motor
        self.step   = step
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

