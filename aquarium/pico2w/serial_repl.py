"""A module to handle serial port communication with an MCU.
"""
from matplotlib.pylab import isin
import glob
from math import inf
import threading
import time
from serial import Serial, SerialException
from io import BufferedWriter
from aquarium import config as cfg

CTRL_C_STR  = '\x03'    # Interrupt
CTRL_D_STR  = '\x04'    # Soft Reset
CTRL_E_STR  = '\x05'    # Enter Paste Mode
PASTE_MODE_PFX  = '=== '
PROMPT_MODE_PFX = '>>> '

LINE_SEP    = "\r"

# --- Helpers: -----------------------------------------------------------------
def last_res(text, pfx=PASTE_MODE_PFX):
    # 1. Find the starting index of the last occurrence of the marker
    idx = text.rfind(pfx)
    
    if idx == -1:   # No input line prefix was found
        raise RuntimeError(
            "No input line prefix was found. "
            f"Expected '{PROMPT_MODE_PFX}' or '{PASTE_MODE_PFX}'."
            )
    
    # 2. Find the first newline (\n) starting from that marker's position
    newline_idx = text.find('\n', idx)
    
    if newline_idx == -1:   # No results from the code block
        return text, ""
    
    # 3. Split the string into two parts: everything up to and including that newline, 
    # and everything after it.
    head = text[:newline_idx]
    last_res = text[newline_idx + 1:]
    
    return head, last_res

# --- REPL: --------------------------------------------------------------------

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
    
def _read_until(repl: Serial, ending, timeout_s=None, buf=None):
    out = bytearray() if buf is None else buf
    t0 = time.time()
    while time.time() - t0 < (inf if timeout_s is None else timeout_s):
        n = repl.in_waiting
        if n:
            out += repl.read(n)
            if out.endswith(ending):
                return bytes(out)
        else:
            time.sleep(0.005)
    raise TimeoutError(f"waiting for {ending!r}, got {bytes(out)!r}")

def run(repl: Serial, code, timeout_s=5.0, buf=None) -> bytes:
    """Elaborate repl transfers.
    """
    repl.write(CTRL_C_STR.encode())
    _read_until(repl, PROMPT_MODE_PFX.encode())     # valve
    repl.reset_input_buffer()
    repl.write(CTRL_E_STR.encode())                 # switch to paste mode    
    _read_until(repl, ending=PASTE_MODE_PFX.encode(), timeout_s=timeout_s)  # paste-mode banner
    if isinstance(code, str):
        payload = (LINE_SEP + code).encode()
    elif isinstance(code, list):
        payload = (LINE_SEP + LINE_SEP.join(code)).encode()
    else: 
        raise TypeError("code should be either a str or a list.")

    # 1. write code:
    repl.write(payload)

    # 2. terminate paste mode and run block
    repl.write(CTRL_D_STR.encode())

    # 3. return echoed command + output
    out = _read_until(repl, PROMPT_MODE_PFX.encode(), timeout_s, buf) # read output
    return out

def send(repl, code: str) -> None:
    """For quick one liners.
    """
    repl.write(CTRL_C_STR.encode())
    _read_until(repl, PROMPT_MODE_PFX.encode())
    repl.reset_input_buffer()
    repl.write((code + '\r\n').encode())
    return

def write(repl, code: str) -> None:
    repl.write((code + '\r\n').encode())

def interrupt(port: Serial) -> None:
    """Write-only Ctrl-C. Safe from a thread that is not the port's reader:
    never reads, so it cannot steal bytes from the reader's stream."""
    port.write(CTRL_C_STR.encode())
    port.flush()

def drain(port:Serial, got:bytearray|None=None, wait=5e-4) -> bytearray|None:
    n = port.in_waiting
    if n:
        if got is not None:
            got.extend(port.read(n))
    else:
        time.sleep(wait)
    return got


def close_quietly(port) -> None:
    """Close a handle that may already be stale. SerialException is an OSError."""
    if port is None:
        return
    try:
        port.close()
    except OSError:
        pass


def hard_reset(repl=None, settle=0.5, timeout=10.0, interval=0.25):
    """machine.reset(), then wait for the REPL to re-enumerate.
 
    The reset invalidates every handle on the device, including `repl` itself,
    so the write is expected to be the last thing that port does and its close
    is expected to fail. Returns a fresh (Serial, path).
    """
    if repl is None:
        repl, _ = find_repl_port()
    try:
        send(repl, "import machine; machine.reset()")
    except OSError:
        pass                    # the node may vanish mid-write
    finally:
        close_quietly(repl)
    return wait_for_repl(timeout=timeout, settle=settle, interval=interval)


def read_to_file(file:BufferedWriter|str, port:Serial, wait_ms:float=5e-1, flush=False):
    f"""
    Sole owner of port.read -- two readers on one Serial get arbitrary disjoint
    fragments.

    `wait_ms` bounds latency, not occupancy: the sleep runs only when in_waiting == 0,
    so while bytes flow the loop free-runs at read speed and cannot cap throughput.
    Set it from detector/observer freshness requirements. It was a suspect for
    device-side laps and is exonerated -- backpressure would lengthen device
    iterations, and device timing shows none.

    flush=True is required by callers that poll os.path.getsize or read the file 
    tail; otherwise the file lags by up to {cfg.comm.TXBUF_DEFAULT-cfg.adc.HDR_LEN} bytes.
    """
    wait = wait_ms / 10**3

    if isinstance(file, BufferedWriter):
        n = port.in_waiting
        if n:
            file.write(port.read(n))
            if flush:
                file.flush()
        else:
            time.sleep(wait)
    elif isinstance(file, str): 
        with open(file, 'wb') as f:
            n = port.in_waiting
            if n:
                f.write(port.read(n))
                if flush:
                    f.flush()
            else:
                time.sleep(wait)
    else:
        raise TypeError("Argument file should be either a path (str) or a file "
                        "object (BufferedWriter).")
    return

def parse_msg(msg:bytes, sep:str=PASTE_MODE_PFX):
    txt = msg.decode("utf-8")
    echo, back = txt.split(sep)[-2:]
    echo = echo.strip()
    back = back[:-len(PROMPT_MODE_PFX)].strip()
    return echo, back