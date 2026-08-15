"""A module to handle serial port communication with an MCU.
"""
import glob
from math import inf
import threading
import time
from serial import Serial, SerialException

from aquarium.pico2w.link_consts import TXBUF_DEFAULT
from aquarium.pico2w.adc_consts import HDR_LEN

CTRL_C_STR  = '\x03'
CTRL_D_STR  = '\x04'
CTRL_E_STR  = '\x05'
PASTE_MODE_SFX  = '=== '
PROMPT_MODE_SFX = '>>> '

def find_repl_port() -> tuple[Serial, str]:
    for path in sorted(glob.glob('/dev/ttyACM*')):
        try:
            s = Serial(path, 115200, timeout=0.3)
            s.write(b'\r\n')
            time.sleep(0.1)
            resp = s.read(s.in_waiting or 1)
            if b'>>>' in resp or b'MicroPython' in resp:
                return s, path
            s.close()
        except SerialException:
            continue
    raise RuntimeError("no REPL port found")

def wait_for_repl(timeout=10.0, settle=0.5, interval=0.25):
    """Poll for a live REPL after a reset. Returns (Serial, path)."""
    time.sleep(settle)          # let stale nodes disappear before globbing
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            return find_repl_port()
        except (RuntimeError, SerialException):
            time.sleep(interval)
    raise TimeoutError("no REPL after reset")
    
def _read_until(repl: Serial, ending, timeout=None):
    out = bytearray()
    t0 = time.time()
    while time.time() - t0 < (timeout if timeout is not None else inf):
        n = repl.in_waiting
        if n:
            out += repl.read(n)
            if out.endswith(ending):
                return bytes(out)
        else:
            time.sleep(0.005)
    raise TimeoutError(f"waiting for {ending!r}, got {bytes(out)!r}")

def run(repl: Serial, code, timeout=5) -> bytes:
    """For elaborate repl transfers.
    """
    repl.write(CTRL_C_STR.encode())
    _read_until(repl, PROMPT_MODE_SFX.encode())     # valve
    repl.reset_input_buffer()
    repl.write(CTRL_E_STR.encode())
    _read_until(repl, PASTE_MODE_SFX.encode(), timeout)         # paste-mode banner
    if isinstance(code, str):
        repl.write((code + '\r\n').encode())
    elif isinstance(code, list):
        repl.write(('\r\n'.join(code) + '\r\n').encode())
    else: raise TypeError("code should be either a str or a list.")
    repl.write(CTRL_D_STR.encode())
    return _read_until(repl, PROMPT_MODE_SFX.encode(), timeout) # read output

def send(repl, code: str) -> None:
    """For quick one liners.
    """
    repl.write(CTRL_C_STR.encode())
    _read_until(repl, PROMPT_MODE_SFX.encode())
    repl.reset_input_buffer()
    repl.write((code + '\r\n').encode())
    return

def interrupt(port: Serial) -> None:
    """Write-only Ctrl-C. Safe from a thread that is not the port's reader:
    never reads, so it cannot steal bytes from the reader's stream."""
    port.write(CTRL_C_STR.encode())
    port.flush()

def drain(port:Serial, stop:threading.Event, got:bytearray|None=None) -> bytearray|None:
    while not stop.is_set():
        n = port.in_waiting
        if n:
            if got is not None:
                got.extend(port.read(n))
        else:
            time.sleep(0.001)
    return got

def read_to_file(path:str, port:Serial, stop:threading.Event, wait:float=5e-4, flush=False):
    f"""
    Sole owner of port.read -- two readers on one Serial get arbitrary disjoint
    fragments.

    `wait` bounds latency, not occupancy: the sleep runs only when in_waiting == 0,
    so while bytes flow the loop free-runs at read speed and cannot cap throughput.
    Set it from detector/observer freshness requirements. It was a suspect for
    device-side laps and is exonerated -- backpressure would lengthen device
    iterations, and device timing shows none.

    flush=True is required by callers that poll os.path.getsize or read the file 
    tail; otherwise the file lags by up to {TXBUF_DEFAULT-HDR_LEN} bytes.
    """
    with open(path, 'wb') as f:
        while not stop.is_set():
            n = port.in_waiting
            if n:
                f.write(port.read(n))
                if flush:
                    f.flush()
            else:
                time.sleep(wait)
    return