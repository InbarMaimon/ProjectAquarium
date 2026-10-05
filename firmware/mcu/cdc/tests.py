"""Diagnostics and characterization for the PCap04 CDC.
 
Every entry point takes the Pcap instance, so a probe can be run against a
differently-configured chip without editing a module.
 
    from cdc.pcap import get
    from cdc import tests
    p = get().bringup()
    tests.monitor(p)
 
Reference sequence ():
    POR(0x88) -> INIT(0x8A) -> write FW (WR_MEM) -> write CONFIG (WR_CONFIG)
    -> INIT(0x8A) -> CDC_START(0x8C)
 
Notes to self, toward real capacitors:
- stable external cap values
- external res values
- use the PCAUX for the external resistor - look for the relevant registers to 
enable channeling the discharge through it, no pull-down and others.
- delay:
    - discharge might be handled solely by the external resistor. Charge is 
    by small internal charge resistor, and should be accompanied by a respective 
    delay both in precharge, up to a charging level that allows switching to full 
    charge safely, and this one should also be delayed.
    - make sure conv_time is larger than c_avrg times (pre- + full- + discharge 
    time).
    - note that discharge time config is deadline.
    - precharge and fullcharge on the other hand are wholy configurational.
"""

import time

from . import config as cfg
from . import pcap

# Spec ceiling of the OLF spread (25 - 96.4 kHz). Used to bound the *shortest*
# T_conv a given CONV_TIME could produce, for the measure_olf guard.
OLF_MAX_HZ = 96_400
MIN_SAFE_PERIOD_MS = 5.0


def measure_olf(p, n_periods=300):
    """f_OLF against the RP2350 crystal, by timing timer-triggered conversions.
 
    Datasheet Reg 11:9: T_conv = 2 * CONV_TIME / f_OLF, so
        f_OLF = n_periods * 2 * CONV_TIME / dt.
    Counted boundary-to-boundary, so the INTN->read latency cancels and only its
    jitter remains, which averages out. Precision is 1/n_periods on the count
    plus ~30 ppm of crystal: default 300 periods is ~0.3%.
 
    Preconditions: bringup() done, C_TRIG_SEL = Timer, conversions running.
    """
    c13 = p.rd_cfg(13)  # Read the register where C_TRIG_SEL is stored.
    if ((c13 >> 2) & 0x07) != 2:
        print("OLF: not timer-triggered (CFG13=0x%02X) -- run bringup()" % c13)
        return None
 
    conv_time = p.conv_time()
    if conv_time == 0:
        print("OLF: CONV_TIME = 0")
        return None
 
    # A conversion boundary is only seen while polling. If the period is close
    # to the read time, missed boundaries inflate dt and the reported f_OLF
    # comes out low with no other symptom. Worst-case OLF is the spec ceiling.
    t_conv_min_ms = 2 * conv_time / OLF_MAX_HZ * 1000
    if t_conv_min_ms < MIN_SAFE_PERIOD_MS:
        print("OLF: T_conv may be as short as %.2f ms -- under the %.0f ms the "
              "poll loop needs. Raise CONV_TIME." % (t_conv_min_ms,
                                                     MIN_SAFE_PERIOD_MS))
        return None
 
    if not p.wait_low():
        print("OLF: INTN stuck high -- not converting?")
        return None
    p.read_raw()                        # clear INTN, align to a boundary
    t0 = time.ticks_us()
    for i in range(n_periods):
        if not p.wait_low():
            print("OLF: conversion stalled at i=%d" % i)
            return None
        p.read_raw()                    # clear -> next conversion re-asserts
    dt_s = time.ticks_diff(time.ticks_us(), t0) / 1_000_000
 
    f_olf = n_periods * 2 * conv_time / dt_s
    print("OLF: CONV_TIME=%d  N=%d  dt=%.3f s  T_conv=%.3f ms"
          % (conv_time, n_periods, dt_s, dt_s / n_periods * 1000))
    print("     f_OLF = %.0f Hz  (%.3f kHz)" % (f_olf, f_olf / 1000))
    return f_olf
 
 
def olf_scaling_check(p, n_periods=100):
    """Confirm the measurement tracks the trigger: double CONV_TIME, the period
    must double. If it does not, measure_olf is timing something else."""
    base = bytes(p.cfg)
    ct = p.conv_time()
    f1 = measure_olf(p, n_periods)
    doubled = ct * 2
    # Little-endian: low byte at the low address. This is the field that was
    # byte-swapped once already, so it is written out explicitly.
    p.write_cfg(overrides={9:  doubled & 0xFF,
                           10: (doubled >> 8) & 0xFF,
                           11: (doubled >> 16) & 0x7F})
    p.restart()
    f2 = measure_olf(p, n_periods)
    p.write_cfg(base)
    p.restart()
    if f1 and f2:
        print("OLF scaling: %.3f kHz vs %.3f kHz at 2x CONV_TIME -> ratio %.4f "
              "(want ~1.0)" % (f1 / 1000, f2 / 1000, f2 / f1))
    return f1, f2


def decode_status(st):
    """(runbit, cdc_active, rdc_ready, [error names], [reset flags]).
 
    STATUS_2 bit 6 is the port error for the *internal* reference, not a
    seventh PC pin. The STATUS_0 reset flags each mean volatile config was
    lost -- which is not an error condition anywhere else in the status word.
    """
    s0, s1, s2 = st[0], st[1], st[2]
    errs = []
    if s1 & 0x01: errs.append("COMB")
    if s1 & 0x02: errs.append("OVFL")
    if s1 & 0x04: errs.append("MUP")
    if s1 & 0x08: errs.append("RDC")
    for b in range(6):
        if s2 & (1 << b):
            errs.append("PC%d" % b)
    if s2 & 0x40:
        errs.append("REF")              # internal reference port
    flags = []
    if s0 & 0x80: flags.append("POR_WDOG")      # watchdog overflow forced a POR
    if s0 & 0x40: flags.append("POR_CFG")       # config bit flipped, forced POR
    if s0 & 0x20: flags.append("CDC_DSP_COLL")  # CDC triggered while DSP busy
    if s0 & 0x10: flags.append("AUTOBOOT")
    return s0 & 1, (s0 >> 1) & 1, (s0 >> 2) & 1, errs, flags
 
 
def monitor(p, prd=1.0, ip=True, window=60.0):
    """Live view of the active result registers. Ctrl-C to stop.
 
    The chip free-runs; this only snapshots the latest result each tick.
    prd     display period, seconds.
    ip      redraw in place.
    window  seconds of history behind min/max and the rail count. A rolling
            window means a startup fluke is forgotten. None/0 = whole run.
    """
    active = p.active_ports() or [0]
    nl = len(active) + 5
    t0 = time.ticks_ms()
    hist = {}
    prev = {}
    win_ms = None if not window else int(window * 1000)
    winlbl = "all" if not window else ("%gs" % window)
    # window=None keeps running scalars rather than a list: an unbounded list
    # would leak one tuple per port per tick and make min/max quadratic.
    agg = {}
    first = True
    try:
        while True:
            vals, st = p.read_results()
            runbit, cdc_active, rdc_rdy, errs, flags = decode_status(st)
            now = time.ticks_ms()
            el = time.ticks_diff(now, t0) / 1000
            mm, ss = int(el) // 60, el % 60
 
            rows = []
            railed = cfg.FULL_SCALE - 0.1
            for i in active:
                v = vals[i]
                if win_ms is None:
                    a = agg.get(i)
                    if a is None:
                        a = [v, v, 0]
                    if v < a[0]: a[0] = v
                    if v > a[1]: a[1] = v
                    if v >= railed: a[2] += 1
                    agg[i] = a
                    lo, hi, rails = a[0], a[1], a[2]
                else:
                    h = hist.setdefault(i, [])
                    h.append((now, v))
                    while h and time.ticks_diff(now, h[0][0]) > win_ms:
                        h.pop(0)
                    seen = [x[1] for x in h]
                    lo, hi = min(seen), max(seen)
                    rails = sum(1 for x in seen if x >= railed)
                q = prev.get(i)
                arr = "->" if q is None else ("up" if v - q > 1e-4 else
                                              "dn" if v - q < -1e-4 else "==")
                prev[i] = v
                c = v * cfg.CREF_PF / 1000.0
                rows.append(
                    f"Res{i} C{i}  {v:.5f}  {arr}  ~{c:.2f} nF  "
                    f"[min {lo:.4f} max {hi:.4f}]  rail x{rails}"
                    )
 
            estr = "none" if not errs else " ".join(errs)
            mark = "" if not errs else "   <-- !!"
            fstr = "none" if not flags else " ".join(flags)
            # read_raw() has already marked the instance dirty by this point.
            fmark = "" if not flags else "   <-- config lost, re-run bringup()"
            lines = ["t=%02d:%04.1f   RUN=%d CDC=%d RDC_rdy=%d  win=%s  "
                     "(Ctrl-C to stop)"
                     % (mm, ss, runbit, cdc_active, rdc_rdy, winlbl)] + rows + [
                     "status      s0=0x%02X s1=0x%02X s2=0x%02X"
                     % (st[0], st[1], st[2]),
                     "errors      %s%s" % (estr, mark),
                     "resets      %s%s" % (fstr, fmark),
                     ""]
            if ip and not first:
                print("\x1b[%dA" % nl, end="")
            for ln in lines:
                print("\x1b[K" + ln)
            first = False
            time.sleep_ms(int(prd * 1000))
    except KeyboardInterrupt:
        print("\nstopped.")
 
 
def session(p=None, overrides=None, prd=1.0, ip=True):
    """Bring up, characterize the oscillator, then watch. The usual entry."""
    if p is None:
        p = pcap.get()
    print("== bring-up ==")
    p.bringup(overrides=overrides)
    measure_olf(p)
    monitor(p, prd=prd, ip=ip)
    return p
