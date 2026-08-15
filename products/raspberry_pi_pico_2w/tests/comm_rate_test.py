"""
Rate is maximal for BLOCK = txbuf. The latter is set at boot time via
setup(txbuf), and cannot be reset later without modifying this function.
Approximate measured rates for the RP pico 2W are:
txbuf   | rate
-------- --------
1036     500 kB/s
2060     620 kB/s
4108     730 kB/s
8204     795 kB/s
(numbers taken to be 2**n + HDR, for some n, and HDR=8 being the header size, 
see vi_test.py.)
"""
import time
import threading
from serial import Serial
import numpy as np

import aquarium.controller.serial_repl as sr
from aquarium.controller import vsp

N_BLOCKS= 100
MARKER  = '$$$'
REENUM_WAIT = 3.0       # sec; USB re-enumeration after a hard reset

# Hard reset
repl, _ = sr.find_repl_port()
sr.send(repl, "import machine; machine.reset()")
try:
    repl.close()
except OSError:
    pass
time.sleep(REENUM_WAIT)

# Open ports
vsp_dict = vsp.get_vsp()
repl: Serial = vsp_dict["repl"]
print(f"repl connected at port {vsp_dict["r_path"]}")
data: Serial = vsp_dict["data"]
print(f"data connected at port {vsp_dict["d_path"]}")

# Clear data TX buffer before writing
data.reset_input_buffer()
for BLOCK in [1036]*5:
    timing_script = f"""
import array, time, link
usb_data = link.setup()
_marker = '{MARKER}'
_b = bytearray({BLOCK})
_mv = memoryview(_b)
print("mv = ", len(_mv))
_sent = 0
_t0 = time.ticks_us()
for _ in range({N_BLOCKS}):
    off = 0
    while off < len(_mv):
        off += usb_data.write(_mv[off:])
    _sent += off
while usb_data._wb.readable():
    pass
_t1 = time.ticks_us()
print(_marker, _sent, time.ticks_diff(_t1, _t0), _marker)   # ±8.9 minutes time limit for ticks_diff.
    """

    # controller side test:
    got = bytearray()
    stop = threading.Event()
    def drain():
        sr.drain(got=got, port=data, stop=stop)
    data.reset_input_buffer()
    t = threading.Thread(target=drain, daemon=True)
    t.start()
    host_t0 = time.perf_counter()
    out = sr.run(repl, timing_script) 
    host_t1 = time.perf_counter()
    stop.set()
    t.join()

    # print(out.decode('utf-8'))
    sent, dev_us = (int(x) for x in out.decode().split(sep=MARKER)[-2].split())

    expected = N_BLOCKS * BLOCK
    print(f"block size: {BLOCK}")
    print(f"expected:   {expected} B")
    print(f"device:     {sent} B in {dev_us/1e6:.4f} s = {sent/dev_us*1e3:.1f} kB/s")
    print(f"host:       {len(got)} B in {host_t1-host_t0:.4f} s")