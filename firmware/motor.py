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

# --- Functions ----------------------------------------------------------------
# Helpers
def _duty_u16(percent: float) -> int:
    """Convert 0-100 % to 0-65535 for machine.PWM.duty_u16()."""
    return int(max(0.0, min(100.0, percent)) / 100.0 * 65535)

class Motor:
    """Owns the pins and the duty state. One instance per session."""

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
        
        # Disable motor
        self.reset_pin.value(False)

        # Set direction
        self.dir_pin.value(direction)

        # Set initial duty
        self.pwm.freq(freq)
        self.pwm.duty_u16(_duty_u16(self.duty))

    def graceful_shutdown(self, ddu=0.1, dt=0.1):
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


class Ramp:
    """Linear duty ramp.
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
