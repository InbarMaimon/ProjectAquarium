import time
import math

import _thread

import motor.waveforms as waveform
import motor.gvcm as gvcm
import motor.tests as tests

# --- Caller variables: --------------------------------------------------------
duration = __DURATION__                     # type: ignore
working_benchmark = __WORKING_BENCHMARK__   # type: ignore

# --- Script: ------------------------------------------------------------------

## Motor setup:
mtr = gvcm.Motor(ceiling=15, timeout=math.inf)
mtr.enable()
print("start")

T = 10  # sec
dt = 0.001  # sec
N = int(T/dt)
f = 4  # Hz
twopi = 2*math.pi

for i in range(N):
    mtr.set_duty(10+10*math.sin(i*dt * f * twopi))
    time.sleep(dt)
    if i%(N//50) == 0:
        print(mtr.duty)

mtr.disable()
