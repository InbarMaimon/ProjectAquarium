import time
import math

import _thread

from cdc import pcap
from cdc import multithreading as mtd

from motor import gvcm
from motor import waveforms

import aux

# --- Constants: ---------------------------------------------------------------
JOIN_SLACK  = 3000      # ms; Pcap.wait_low() can overrun by up to 2000ms.

# --- Caller variables: --------------------------------------------------------
duration            = __DURATION__              # type: ignore
working_benchmark   = __WORKING_BENCHMARK__     # type: ignore
test_label          = __TEST_LABEL__            # type: ignore
print("duration = ", duration/1000, "s") 
print("working_benchmark =", working_benchmark)
print("test label =", test_label)

# --- Run script: --------------------------------------------------------------
d_long  = duration
d_short = d_long / 10
timeout = 50*d_long

cfg = {'ceiling': 30, 'timeout': timeout, 'step_size': 1}
mtr = gvcm.Motor(**cfg)

## Task loading
tsk = aux.TaskRing()
di = 0; target = 12; task_duration = d_long; dpms = target/task_duration
tsk.push(waveforms.ramp(dpms, di, target), duration=task_duration)
av = target; amp = 8; cycle_ms=500; task_duration = 5*d_long
tsk.push(waveforms.sine(av, amp, cycle_ms), duration=task_duration)
di = mtr.duty; target = 12; task_duration = 5*d_long; dpms = (target-di)/task_duration
tsk.push(waveforms.ramp(dpms, di, target), duration=task_duration)
av = target; amp = 8; cycle_ms=50; task_duration = 10*d_long
tsk.push(waveforms.sine(av, amp, cycle_ms), duration=task_duration)
print('Tasks loaded.')
print('Tasks:\n', tsk)
td = tsk.total_duration()
print('Total duration:', td, "ms")

## CDC setup
p = pcap.get()
sensor = mtd.Sensor(so=p)

## Run
lead = 500  # ms
tail = 500  # ms
sense_duration = lead + tsk.total_duration() + tail
sensor = sensor.start(sense_duration, override=working_benchmark)   # secondary thread created here
print(
    f'cdc on:       {p.on}\n'
    f'cdc healthy:  {p.is_ok()}.'
    )

# Run motor
try:
    aux.drive(mtr, tsk, dt_us=aux.DT_US, verbose=True)
finally:
    mtr.disable()
    sensor.join(tail + JOIN_SLACK)

# Finish
time.sleep_ms(100)

# Turn motor off
if mtr.enabled == True:
    print("motor: motor is still enabled.")

print(f"Test {test_label} terminated.")
