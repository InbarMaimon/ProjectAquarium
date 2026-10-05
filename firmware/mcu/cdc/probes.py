"""
One-off probes and register-level experiments for the PCap04.

Not the regression suite -- these poke registers directly, leave the chip in
odd states, and several are destructive-adjacent. Purpose is to find something
out, no to test the rig.

Every entry point takes a Pcap instance. Nothing here constructs a bus:
a second SPI object on SPI0 would contend with the driver's.

    from cdc.pcap import get
    from cdc import probes
    p = get()
    probes.idle_check(p)

Probes that write registers directly go through p.wr_cfg(), which keeps the
intended image in step. Probes that leave the chip misconfigured say so and
end with p.restart().

Several of these issue a POR, which wipes volatile config. Pcap.op() flags the
instance dirty when it sees one, so a later verify_cfg() refuses rather than
diffing against an image the chip no longer holds. Run p.bringup() afterwards.
"""

from machine import Pin, ADC
import time

from . import config as cfg
from .pcap import (
    Pcap,
    OP_POR, OP_INIT, OP_CDC_START, TEST_READ_OK,
    REG_RUNBIT, ADDR_STAT0,  u32_le)


# ---- register addresses used only here ---------------------------------------
REG_OX   = 0x01
REG_CFG2     = 0x02     # discharge-resistor selection
REG_CFG3     = 0x03     # RCHG_SEL, AUX_PD_DIS, RDCHG_EXT_PERM
REG_DISCH_LO = 0x0C     # DISCHARGE_TIME[7:0]
REG_TRIG     = 0x0D     # DISCHARGE_TIME[9:8] + C_TRIG_SEL
REG_WD_DIS   = 0x1C
REG_BG       = 0x22     # AUTOSTART, BG_PERM
REG_MEM_CTRL = 0x36     # 54: arms nv_store / nv_recall / nv_erase

MEM_RECALL_EN = 0x59
OP_NV_RECALL  = 0x99

NVRAM_BYTES = 1024
PIN_AUX_TAP = cfg.PIN_AUX_TAP

# ---- status ------------------------------------------------------------------
def status_direct(p:Pcap, which=None):
    """STATUS_0/1/2 by direct addressing rather than auto-increment.

    which=None returns all three. Disagreement with read_raw()'s status bytes
    means the direct-addressing form is unreliable, and every other direct read
    in this module is then suspect.
    """
    if which is None:
        return tuple(p.rd_res(ADDR_STAT0 + i) for i in range(3))
    return p.rd_res(ADDR_STAT0 + which)


def check_direct_addressing(p):
    """Does direct addressing agree with the auto-increment read? If not,
    every direct-addressed read elsewhere is suspect."""
    direct = status_direct(p, which=0)
    inc = p.read_raw()[1][0]
    print("  direct=0x%02X  auto-increment=0x%02X  agree=%s"
          % (direct, inc, direct == inc))
    return direct, inc
 
 
def handshake(p, n=2):
    """Repeat the datasheet's link test. 0x11 ok; 0x88 endian swap;
    0xEE inverted; 0x77 both."""
    seen = [p.test_read() for _ in range(n)]
    print("  test_read:", " ".join("0x%02X" % v for v in seen),
          "->", "ok" if all(v == TEST_READ_OK for v in seen) else "FAULT")
    return seen
 
 
def idle_check(p):
    """Report every enable bit that decides whether the chip is running."""
    c1 = p.rd_cfg(REG_OX)
    c13 = p.rd_cfg(REG_TRIG)
    c28 = p.rd_cfg(REG_WD_DIS)
    c34 = p.rd_cfg(REG_BG)
    c47 = p.rd_cfg(REG_RUNBIT)
    st = p.status()
    s0 = st[0]
    print("  CFG47 RUNBIT   :", c47 & 1, "(idle=0)")
    print("  CFG1  OX_RUN   :", c1 & 0x07, "(idle=0)  OX_DIS:", (c1 >> 7) & 1,
          "OX_STOP:", (c1 >> 3) & 1)
    print("  CFG34 AUTOSTART:", (c34 >> 4) & 1, "(idle=0)  BG_PERM:",
          (c34 >> 5) & 1)
    print("  CFG13 C_TRIG   :", (c13 >> 2) & 0x07, "(0=continuous, 2=timer)")
    print("  CFG28 WD_DIS   :", hex(c28), "(0x00=wd armed, 0x5A=off)")
    print("  STAT0          :", hex(s0),
          "RUNBIT:", s0 & 1, "CDC_act:", (s0 >> 1) & 1, "RDC_rdy:", (s0 >> 2) & 1,
          "AUTOBOOT:", (s0 >> 4) & 1, "COLL:", (s0 >> 5) & 1,
          "POR_CFG:", (s0 >> 6) & 1, "POR_WDOG:", (s0 >> 7) & 1)
    if s0 & 0xE0:
        print("  ^ chip reset since the last write_cfg(): config is gone, the "
              "intended image is stale. Run p.bringup().")
    # STATUS_1 bits 7:4 are n.c. test bits -- do not read meaning into them.
    print("  STATUS_1/2     : 0x%02X 0x%02X" % (st[1], st[2]))
 
 
# ---- watchdog ----------------------------------------------------------------
def watchdog_timing(p:Pcap, samples=30, step_ms=2000, wd_off=False):
    """How long until the watchdog clears volatile config?
 
    Writes a canary (CFG1 OX_RUN = 1) after a POR and watches it. With
    wd_off=True the watchdog is disabled first (CFG28 = 0x5A), which should
    make the canary survive indefinitely -- that is the control, and running
    both is the only way the result means anything.
    """
    p.run_por()
    if wd_off:
        p.wr_cfg(REG_WD_DIS, cfg.WD_DIS)
    p.wr_cfg(REG_OX, 0x01)
    t0 = time.ticks_ms()
    cleared_at = None
    for i in range(samples):
        time.sleep_ms(step_ms)
        el = time.ticks_diff(time.ticks_ms(), t0) / 1000
        c1 = p.rd_cfg(REG_OX)
        s0 = p.status()[0]  # register STATUS_0
        print("  %5.1f s  cfg1=0x%02X  stat0=0x%02X" % (el, c1, s0))
        if c1 == 0x00 and cleared_at is None:
            cleared_at = el
            print("  canary cleared at %.1f s" % el)
            break
    if wd_off:
        p.wr_cfg(REG_WD_DIS, 0x00)
    if cleared_at is None:
        print("  canary survived %d samples (wd_off=%s)" % (samples, wd_off))
    return cleared_at


# ---- run permission ----------------------------------------------------------
def run_permission(p, settle_ms=50):
    """Does the chip convert on RUNBIT alone, or does it need CDC_START?
 
    Reads twice at each stage: results that change between reads mean it is
    converting. Restores the registers it touched on the way out.
    """
    def _pair(tag):
        a = p.read_results()[0]
        time.sleep_ms(settle_ms)
        b = p.read_results()[0]
        print("  %-14s changing=%s  Res0=%.5f" % (tag, a != b, b[0]))
        return a != b
 
    p.wr_cfg(REG_RUNBIT, 0x00)
    p.op(OP_INIT)
    time.sleep_ms(10)
    p.op(OP_CDC_START)
    time.sleep_ms(settle_ms)
    started = _pair("CDC_START:")
 
    print("  CFG1=0x%02X CFG34=0x%02X" % (p.rd_cfg(REG_OX), p.rd_cfg(REG_BG)))
    p.wr_cfg(REG_OX, 0x01)      # OX_RUN permanent
    p.wr_cfg(REG_BG, 0x20)          # BG_PERM
    p.op(OP_INIT)
    try:
        p.wr_cfg(REG_RUNBIT, 0x01)  # runbit alone, no CDC_START
        time.sleep_ms(10)
        runbit_only = _pair("RUNBIT only:")
        print("  CFG1=0x%02X CFG34=0x%02X"
              % (p.rd_cfg(REG_OX), p.rd_cfg(REG_BG)))
    finally:
        p.wr_cfg(REG_RUNBIT, 0x00)
        p.wr_cfg(REG_OX, 0x00)
        p.wr_cfg(REG_BG, 0x00)
    print("  chip left idle -- p.restart() to resume measuring")
    return started, runbit_only
 
 
# ---- NVRAM behaviour ---------------------------------------------------------
def _seed(p:Pcap):
    """POR to a known accepting state, then write two canaries."""
    p.run_por()
    p.wr_cfg(REG_WD_DIS, cfg.WD_DIS)# disable watchdog first, or it eats the canary
    p.wr_cfg(REG_OX, 0x01)          # OX/OHF clock runs permanently.
    c28, c1 = p.rd_cfg(REG_WD_DIS), p.rd_cfg(REG_OX)
    print("  seeded : cfg28=0x%02X cfg1=0x%02X stat0=0x%02X"
          % (c28, c1, p.status()[0]))
    return c28 == cfg.WD_DIS and c1 == 0x01
 
 
def _verdict(p, on_wiped, on_intact):
    c28, c1 = p.rd_cfg(REG_WD_DIS), p.rd_cfg(REG_OX)
    print("  after  : cfg28=0x%02X cfg1=0x%02X stat0=0x%02X"
          % (c28, c1, p.status()[0]))
    if c28 == 0x00 and c1 == 0x00:
        print("  VERDICT:", on_wiped)
        return "wiped"
    if c28 == 0x5A and c1 == 0x01:
        print("  VERDICT:", on_intact)
        return "intact"
    print("  VERDICT: partial/unexpected -- inspect")
    return "partial"
 
 
def nv_recall_effect(p, confirm=False):
    """Does nv_recall overwrite live config with the blank NVRAM?
 
    Arms MEM_CTRL (CFG54), which is the same register that arms nv_store and
    nv_erase. A wrong opcode after this point writes flash. Requires
    confirm=True.
    """
    if not confirm:
        print("  refused: arms MEM_CTRL. Pass confirm=True if that is intended.")
        return None
    print("nv_recall_effect:")
    if not _seed(p):
        print("  ABORT: seed did not take -- re-run")
        return None
    p.wr_cfg(REG_MEM_CTRL, MEM_RECALL_EN)
    p.op(OP_NV_RECALL)
    time.sleep_ms(20)
    return _verdict(p,
                    "recall OVERWROTE volatile config with blank NVRAM",
                    "recall left volatile config intact (gated or no-op)")
 
 
def init_effect(p):
    """Does the INIT opcode recall NVRAM over live config, or not?
 
    Decides whether INIT must run before the config burst or may run after.
    Touches no memory-control register, so it is safe to run.
    """
    print("init_effect:")
    if not _seed(p):
        print("  ABORT: seed did not take -- re-run")
        return None
    p.op(OP_INIT)
    time.sleep_ms(20)
    return _verdict(p,
                    "INIT wipes config -- it must run BEFORE the config burst",
                    "INIT leaves config intact -- 'copies NVRAM' does not "
                    "describe the opcode")
 
 
def nvram_shape(p:Pcap, n=NVRAM_BYTES, chunk=128):
    """Map which NVRAM addresses are non-zero. Read-only.
 
    Read in chunks: rd_mem takes a length, so this is a handful of transactions
    rather than one per byte.
    """
    p.run_por()
    buf = bytearray()
    a = 0
    while a < n:
        k = min(chunk, n - a)
        buf.extend(p.rd_mem(a, k))
        a += k
    mem = bytes(buf)
    nz = [a for a, v in enumerate(mem) if v]
    print("  nonzero: %d/%d" % (len(nz), n))
    print("  first 16 nonzero addrs:", nz[:16])
    print("  fw region 0..703 nonzero:", sum(1 for a in nz if a <= 703))
    if n >= 1024:
        print("  trim 1022..1023: 0x%02X 0x%02X" % (mem[1022], mem[1023]))
    print("  first 32 bytes:", " ".join("%02X" % v for v in mem[:32]))
    return mem
 
 
# ---- discharge path ----------------------------------------------------------
def probe_discharge(p, c2, c3, settle_ms=200):
    """Set CFG2/CFG3 (discharge-resistor selection) and read Res0.
 
    RCHG_SEL in CFG3 bit 0 is INVERTED relative to the datasheet on this part:
    0 -> 10k, 1 -> 180k. Verified by RC fit, not assumed.
    """
    if p.rd_cfg(0x10) == 0 and p.rd_cfg(0x0E) == 0:
        print("  config blank -- run p.bringup() first")
        return None
    p.wr_cfg(REG_RUNBIT, 0x00)
    p.wr_cfg(REG_CFG2, c2)
    p.wr_cfg(REG_CFG3, c3)
    p.op(OP_INIT)
    p.wr_cfg(REG_RUNBIT, 0x01)
    p.op(OP_CDC_START)
    time.sleep_ms(settle_ms)
    res, st = p.read_raw()
    v = u32_le(res, 0)
    print("  CFG2=0x%02X CFG3=0x%02X -> Res0=0x%08X (%.5f) s2=0x%02X"
          % (c2, c3, v, v / (1 << cfg.FPP), st[2]))
    return v
 
 
def probe_internal_discharge(p, settle_ms=300):
    """Internal 90k discharge with the deadline opened to its maximum.
 
    60 nF through 90k is ~5.4 ms, far outside the 0-20 us CDC window, so the
    expected outcome is saturation. This exists to establish that baseline,
    not to measure anything.
    """
    p.wr_cfg(REG_RUNBIT, 0x00)
    p.wr_cfg(REG_CFG2, 0x58)                        # internal 90k
    p.wr_cfg(REG_CFG3, 0x11)                        # external discharge off
    p.wr_cfg(REG_DISCH_LO, 0xFF)                    # DISCHARGE_TIME[7:0]
    p.wr_cfg(REG_TRIG, 0x0B)                        # [9:8]=3 -> 1023, timer kept
    p.wr_cfg(REG_RUNBIT, 0x01)
    p.op(OP_INIT)
    p.op(OP_CDC_START)
    time.sleep_ms(settle_ms)
    res, st = p.read_raw()
    print("  Res0=0x%08X s2=0x%02X" % (u32_le(res, 0), st[2]))
    print("  chip left misconfigured -- p.restart() to restore")
 
 
def probe_pcaux_load(p, settle_ms=300):
    """Is PCAUX shunting charge when permanently connected?
 
    Both passes use the internal 90k with a long deadline, so the TDC
    saturates either way and the result is a baseline. The only difference is
    CFG3 bit 1, RDCHG_EXT_PERM. A change in the error flags between the two
    passes is the signal.
    """
    def _one(c3, tag):
        p.wr_cfg(REG_RUNBIT, 0x00)
        p.wr_cfg(REG_CFG2, 0x58)
        p.wr_cfg(REG_CFG3, c3)
        p.wr_cfg(REG_DISCH_LO, 0xFF)
        p.wr_cfg(REG_TRIG, 0x0B)
        p.wr_cfg(REG_RUNBIT, 0x01)
        p.op(OP_INIT)
        p.op(OP_CDC_START)
        time.sleep_ms(settle_ms)
        res, st = p.read_raw()
        print("  %s CFG3=0x%02X Res0=0x%08X s2=0x%02X"
              % (tag, c3, u32_le(res, 0), st[2]))
        return u32_le(res, 0), st[2]
 
    base = _one(0x51, "PERM=0 base:")
    shunt = _one(0x53, "PERM=1 shnt:")
    print("  chip left misconfigured -- p.restart() to restore")
    return base, shunt
 
 
# ---- PCAUX monitoring tap ----------------------------------------------------
# GP28 sits on the PCAUX node. It must never be driven as an output while the
# PCap04 is powered: it would contend with the chip, and 3.3 V into R4 = 100 Ohm
# is 33 mA, past the RP2350 pin limit. ADC and Pin.IN are safe with CDC running.
 
def watch_pcaux(n=20000):
    """Peak-to-peak span on the PCAUX tap. Passive; safe while converting."""
    a = ADC(PIN_AUX_TAP)
    lo, hi = 65535, 0
    for _ in range(n):
        v = a.read_u16()
        if v < lo:
            lo = v
        if v > hi:
            hi = v
    print("  ADC span: lo=%d hi=%d delta=%d (~%.3f V)"
          % (lo, hi, hi - lo, (hi - lo) * 3.3 / 65535))
    return lo, hi
 
 
def probe_pcaux_pulldown(p:Pcap, settle_ms=2):
    """Weak pull-up onto PCAUX with the chip idle: reads 0 if R4 -> GND is
    continuous. Only valid after a POR, when PCAUX is high-Z -- a pull-up
    against a driving chip is a fight, not a measurement.
 
    The pull is always cleared, including on exception, before returning.
    """
    p.run_por()
    try:
        g = Pin(PIN_AUX_TAP, Pin.IN, Pin.PULL_UP)
        time.sleep_ms(settle_ms)
        v = g.value()
        print("  PCAUX with pull-up:", v,
              "(0 = R4 to GND continuous, 1 = open)")
        return v
    finally:
        Pin(PIN_AUX_TAP, Pin.IN)        # clear the pull before the chip drives
        time.sleep_ms(settle_ms)