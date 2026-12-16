"""A module to open a Virtual Serial Port on top of an existing single REPL 
port.
"""

from serial import Serial, SerialException
import glob
import time
from typing import Optional

from aquarium.pico2w import serial_repl as sr

MARKER = b'\xA5\xA5DATAPORT'

def find_data_port(repl, marker=MARKER, timeout=3) -> tuple[Serial, str]:
    candidates = [p for p in sorted(glob.glob('/dev/ttyACM*')) if p != repl.port]
    k = len(candidates)

    # Open serial ports
    s: list[Optional[Serial]] = [None] * k
    for i in range(k):
        path = candidates[i]
        try:
            s[i] = (Serial(path, 115200, timeout=0.3))
        except SerialException:
            continue

    _bytes_marker = len(marker)
    sr.run(repl, [
        "from comm import link",
        "usb_data = link.setup()",
        f"_bytes_written = usb_data.write({marker!r})",
        f"print('marker passed successfully!' if _bytes_written == {_bytes_marker} else 'marker failed to pass!')"
    ])    # Device emits marker on the data interface

    # Find match
    winner = None
    w_path = None
    found = False
    t0 = time.time()
    while not found and time.time() - t0 < timeout:
        for i in range(k):
            port: Serial | None = s[i]
            if port is None: continue
            try:
                content = port.read(port.in_waiting or len(marker))
                if marker in content:
                    winner = port
                    w_path = candidates[i]
                    found = True
                    break
            except SerialException:
                continue
        time.sleep(0.1)

    # Close ports
    for p in s:
        if p is None: continue
        if p == winner:
            continue
        try:
            p.close()
        except SerialException:
            continue

    if winner is not None and w_path is not None:
        return winner, w_path
    
    raise RuntimeError("data port never identified.")


def get_vsp(repl=None, verbose=False):
    """Discover the REPL/data pair. Reuses an already-open repl if given."""
    if repl is None:
        repl, repl_path = sr.find_repl_port()
    else:
        repl_path = repl.port
    data, data_path = find_data_port(repl)
 
    if verbose:
        print("REPL path:", repl_path)
        print("data path:", data_path)
 
    return {"repl": repl, "data": data, "r_path": repl_path, "d_path": data_path}


def reset_and_get_vsp(report=False, settle=0.5, timeout=10.0):
    """Hard reset, wait out the re-enumeration, then open the pair."""
    repl, _ = sr.hard_reset(settle=settle, timeout=timeout)
    return get_vsp(repl=repl, verbose=report)

    
if __name__ == '__main__':
    res = get_vsp()
    for k in res.keys():
        print(k, "\t: ", res[k])