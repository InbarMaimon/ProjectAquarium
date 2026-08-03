#!/usr/bin/env python3
"""Pull ADC captures from the Pico 2 and save them.

  python3 capture.py --test
  python3 capture.py -n 50000 -o run001
"""
import argparse, sys, time
import numpy as np
import serial

PORT = "/dev/ttyACM0"
ADC_CLK = 48e6
CYCLES = 96
COUNTS_PER_VOLT = 19741 / 16.0   # from doc S5, rescaled: FIFO is right-aligned


def sample_rate(div):
    return ADC_CLK / CYCLES if div == 0 else ADC_CLK / (div + 1)


def _cmd(s, line, timeout=15.0):
    s.reset_input_buffer()
    s.write(line.encode())
    s.flush()
    t0 = time.time()
    while True:
        r = s.readline().decode(errors="replace").strip()
        if r:
            return r
        if time.time() - t0 > timeout:
            raise TimeoutError("no response to %r" % line)


def capture(s, n, div=0, ch=0):
    hdr = _cmd(s, "CAP %d %d %d\n" % (n, div, ch))
    if not hdr.startswith("DATA"):
        raise RuntimeError("device said: %s" % hdr)
    nb = int(hdr.split()[1])

    data = bytearray()
    while len(data) < nb:
        chunk = s.read(nb - len(data))
        if not chunk:
            raise TimeoutError("short read: %d/%d bytes" % (len(data), nb))
        data += chunk
    return np.frombuffer(bytes(data), dtype="<u2")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-p", "--port", default=PORT)
    ap.add_argument("-n", type=int, default=50000, help="samples")
    ap.add_argument("-d", "--div", type=int, default=0, help="0 = 500 kS/s")
    ap.add_argument("-c", "--ch", type=int, default=0, help="0 = GP26")
    ap.add_argument("-o", "--out", default=None, help="basename; writes .npy + .csv")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()

    with serial.Serial(a.port, timeout=5) as s:
        time.sleep(0.3)
        if a.test:
            print(_cmd(s, "PING\n"))
            print(_cmd(s, "TEST\n"))
            return

        raw = capture(s, a.n, a.div, a.ch)

    fs = sample_rate(a.div)
    v = raw / COUNTS_PER_VOLT
    t = np.arange(len(raw)) / fs

    print("n=%d  fs=%.1f kS/s  span=%.1f ms" % (len(raw), fs / 1e3, 1e3 * len(raw) / fs))
    print("counts: min=%d max=%d mean=%.1f" % (raw.min(), raw.max(), raw.mean()))
    print("volts : min=%.4f max=%.4f mean=%.4f  pp=%.4f"
          % (v.min(), v.max(), v.mean(), v.max() - v.min()))
    if raw.max() >= 4095:
        print("WARNING: clipped at full scale", file=sys.stderr)

    if a.out:
        np.save(a.out + ".npy", raw)
        np.savetxt(a.out + ".csv", np.column_stack([t, v]),
                   delimiter=",", header="t_s,v_pin", comments="")
        print("wrote %s.npy %s.csv" % (a.out, a.out))


if __name__ == "__main__":
    main()
