import time
import math

import _thread

from cdc import pcap
from motor import multithreading as mtd

import motor.waveforms as waveforms

# --- Caller variables: --------------------------------------------------------
duration = __DURATION__                     # type: ignore
working_benchmark = __WORKING_BENCHMARK__   # type: ignore
print("duration = ", duration/1000, "s") 
print("working_benchmark =", working_benchmark)

# --- Run script: --------------------------------------------------------------
d_long  = duration
d_short = d_long / 10
timeout = 10*d_long

## Board setup
cfg = {'ceiling': 20, 'timeout': timeout, 'step_size': 1}
dt_us = 500
board = mtd.Board(cfg, dt_us=dt_us)
mtr = board.mtr
msg = board.msg     # a ring stack
tsk = board.tsk     # another ring stack
print('Board on.')
print("timeout = ", mtr.timeout)

## Task loading
di = 0; target = 12; dps = 2*target/duration
tsk.push(waveforms.ramp(dps, di, target), duration=d_long)
av = target; amp = 7; cycle_ms=500
tsk.push(waveforms.sine(av, amp, cycle_ms), duration=5*d_long)
di = mtr.duty; target = 12; dps = 2*target/duration
tsk.push(waveforms.ramp(dps, di, target), duration=d_long)
av = target; amp = 5; cycle_ms=33
tsk.push(waveforms.sine(av, amp, cycle_ms), duration=5*d_long)
print('Tasks loaded.')
print('Tasks:\n', tsk)
print('Total duration:', tsk.total_duration(), "ms")

## CDC setup
p = pcap.get()
p.bringup(override=working_benchmark)
print(
    f'cdc on:       {p.on}\n'
    f'cdc healthy:  {p.is_ok()}.'
    )

## Run
board.turn_on()
try:
    th_id = _thread.start_new_thread(mtd.main, (board, board.go))
    print("board.go = ", board.go)

    
    # Task 1:
    s1 = board.start_task()
    try:
        board.wait_task(s1, timeout)
    except RuntimeError as e:
        print(f"RuntimeError: {e}\n\nmsg = ", msg, '\n')
    print("motor: task ramp completed.")

    # Task 2:
    s2 = board.start_task()
    try:
        board.wait_task(s2, timeout)
    except RuntimeError as e:
        print(f"RuntimeError: {e}\n\nmsg = ", msg, '\n')
    print("motor: task sine completed.")

    # Task 3:
    s3 = board.start_task()
    try:
        board.wait_task(s3, timeout)
    except RuntimeError as e:
        print(f"RuntimeError: {e}\n\nmsg = ", msg, '\n')
    print("motor: task ramp completed.")

    # Task 4:
    s4 = board.start_task()
    try:
        board.wait_task(s4, timeout)
    except RuntimeError as e:
        print(f"RuntimeError: {e}\n\nmsg = ", msg, '\n')
    print("motor: task sine completed.")

    p.ex_t = math.inf

    if not p.on:
        print("CDC: finished.")
finally:
    # Turn core 1 off
    board.stop(timeout=timeout)

# Finish
time.sleep_ms(100)

# # Turn CDC off
# if p.on:
#     raise RuntimeError("Export loop terminated by Pcap object is still on.")
# p.deown()

# Turn motor off
if mtr.enabled == True:
    print("motor: motor is still enabled.")
print("Test 2 terminated.")
while not board.done:
    time.sleep_ms(100)
