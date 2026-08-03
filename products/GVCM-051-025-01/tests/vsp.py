import serial
import glob
import time
from typing import Optional

def find_repl_port():
    for path in sorted(glob.glob('/dev/ttyACM*')):
        try:
            s = serial.Serial(path, 115200, timeout=0.3)
            s.write(b'\r\n')
            time.sleep(0.1)
            resp = s.read(s.in_waiting or 1)
            if b'>>>' in resp or b'MicroPython' in resp:
                return s, path
            s.close()
        except serial.SerialException:
            continue
    raise RuntimeError("no REPL port found")

def set_data_port(repl):
    run(repl, [
        "import usb.device",
        "from usb.device.cdc import CDCInterface",
        "cdc = CDCInterface()",
        "cdc.init(timeout=0)",
        "usb.device.get().init(cdc, builtin_driver=True)"
        ])
    time.sleep(0.5)
    repl, repl_path = find_repl_port()
    # print(repl.read(repl.in_waiting or 1))
    return repl, repl_path

def find_data_port(repl, marker=b'\xA5\xA5DATAPORT', timeout=3):
    candidates = [p for p in sorted(glob.glob('/dev/ttyACM*')) if p != repl.port]
    k = len(candidates)

    # Open serial ports
    s: list[Optional[serial.Serial]] = [None] * k
    for i in range(k):
        path = candidates[i]
        try:
            s[i] = (serial.Serial(path, 115200, timeout=0.3))
        except serial.SerialException:
            continue

    run(repl, f"cdc.write({marker!r})") # Device emits marker on the data interface

    # Find match
    winner = None
    found = False
    t0 = time.time()
    while not found and time.time() - t0 < timeout:
        for i in range(k):
            try:
                content = s[i].read(s[i].in_waiting or len(marker))
                if marker in content:
                    winner = (s[i], candidates[i])
                    found = True
                    break
            except serial.SerialException:
                continue
        time.sleep(0.1)

    # Close ports
    for port in s:
        if port == winner:
            continue
        try:
            port.close()
        except serial.SerialException:
            continue

    if winner is not None:
        return winner
    
    raise RuntimeError("data port never identified")

def get_vsp(report=False):

    repl, repl_path = find_repl_port()
    repl, repl_path = set_data_port(repl)
    data, data_path = find_data_port(repl)

    if report:
        print("repl path:", repl_path)
        print("data path:", data_path)

    return {"repl":repl, "data":data, "r_path": repl_path, "d_path": data_path}