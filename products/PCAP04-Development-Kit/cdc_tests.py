"""
PCap04 bring-up: load firmware into SRAM, configure, run, read the 3
on-board 10 pF floating caps. Pico 2 / RP2350, SPI0, mode 1, MSB-first, 1 MHz.

The board's NVRAM arrived blank, so the firmware must be pushed into volatile 
SRAM every boot.
 
Firmware + config blobs and the bring-up sequence are taken verbatim from the
ScioSense reference, sciosense/pcap04-sample-code, Core/Src/main.c
(standard_fw[548], standard_cfg_bytewise[52]).
Compare also the datasheet, p. 105 bring-up procedure, under System Reset.
 
Reference sequence (note: INIT *is* run after config -- it reinitializes the
front end/processor; it does NOT recall NVRAM, that's NV_RECALL 0x99):
    POR(0x88) -> INIT(0x8A) -> write FW (WR_MEM) -> write CONFIG (WR_CONFIG)
    -> INIT(0x8A) -> CDC_START(0x8C)
 
Config is the reference standard config (timer trigger, CONV_TIME=2000 -> ~12.5
Hz, C_AVRG=32, all mandatory ams bits set) with two registers overridden for
the on-board floating caps:
    CFG4 0x10 -> 0x31  (floating | single, stray=both, external ref = PC0-PC1)
    CFG6 0x0F -> 0x3F  (enable all 6 cap ports = 3 floating pairs)
 
Usage:  import cdc_bringup as cb ; cb.run()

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

from machine import Pin, SPI
import time
 
SPI_ID = 0
SCK, MOSI, MISO, SSN = 18, 19, 16, 17
spi = SPI(SPI_ID, baudrate=1_000_000, polarity=0, phase=1, firstbit=SPI.MSB,
          sck=Pin(SCK), mosi=Pin(MOSI), miso=Pin(MISO))
cs = Pin(SSN, Pin.OUT, value=1)

# ---- constants ---------------------------------------------------------------
# bit conventions
SSN_LISTEN = 0
SSN_IDLE = 1

# opcodes
OP_POR, OP_INIT, OP_CDC_START = 0x88, 0x8A, 0x8C
WR_MEM, RD_MEM = 0xA0, 0x20          # NVRAM/SRAM, 6-bit op + 10-bit addr
WR_CFG_HI, RD_CFG_HI = 0xA3, 0x23
WR_CFG_LO, RD_CFG_LO = 0xC0, 0xC0    # config, addr byte = 0xC0 | (addr & 0x3F)

# masks
MASK_2R = 0x03
MASK_6R = 0x3F
MASK_BYTE = 0xFF

# data
DUMMY = 0x00
RES_N = 8       # 4 bytes per value
RES_LEN = 32    # in bytes
STAT_LEN = 3    # in bytes

CREF_PF = 6e4                       # external ref = on-board PC0-PC1 cap
FPP = 27                            # result format 5i.27f (1.0 == 0x08000000) 

# Pico pin numbers
P_MISO_PG1 = 16
P_SSN_PG0 = 17
P_SCK_SCL = 18
P_MOSI_SDA = 19
P_PG5 = 20

# CFG overrides for the on-board floating caps (indices into STANDARD_CFG)
CFG3_DEF_RCH = 0x11
CFG4_FLOATING = 0x31
CFG6_ALL_PORTS = 0x3F

STANDARD_FW = bytes((   # that's from ref_main.c, which is a copy of the main.c
    # file at:
    # https://github.com/sciosense/pcap04-sample-code/blob/main/PCap04_Sample_Code/Core/Src/
    0x24,0x05,0xA0,0x01,0x20,0x55,0x42,0x5C,0x48,0xB1,0x07,0x92,0x02,0x20,0x13,0x02,
    0x20,0x93,0x02,0xB2,0x02,0x78,0x20,0x54,0xB3,0x06,0x91,0x00,0x7F,0x20,0x86,0x20,
    0x54,0xB6,0x03,0x72,0x62,0x20,0x54,0xB7,0x00,0x00,0x42,0x5C,0xA1,0x00,0x49,0xB0,
    0x00,0x49,0x40,0xAB,0x5D,0x92,0x1C,0x90,0x02,0x7F,0x20,0x86,0x66,0x67,0x76,0x77,
    0x66,0x7A,0xCF,0xCD,0xE6,0x43,0xF1,0x44,0x29,0xE0,0x7A,0xDC,0xE7,0x41,0x32,0xAA,
    0x01,0x99,0xFD,0x7B,0x01,0x7A,0xCF,0xEB,0xE6,0x43,0xF1,0x44,0x29,0xE0,0x7A,0xC1,
    0xE7,0x41,0x32,0x6A,0xDE,0x44,0x7A,0xCF,0xEA,0xE6,0x43,0xF1,0x44,0x29,0xE0,0x6A,
    0xDF,0x44,0x7A,0xC4,0xE7,0x41,0x32,0xAB,0x05,0x7A,0xC1,0xE1,0x43,0xE0,0x3A,0x7A,
    0xC0,0xE1,0x43,0xE0,0x3A,0x02,0x7A,0xCF,0xE6,0xE6,0x43,0xF1,0x44,0x29,0xE0,0x7A,
    0xEF,0x44,0x02,0x20,0x9D,0x84,0x01,0x21,0x2E,0x21,0x74,0x20,0x37,0xC8,0x7A,0xE7,
    0x43,0x49,0x11,0x6A,0xD4,0x44,0x7A,0xC1,0xD8,0xE6,0x43,0xE9,0x44,0x1C,0x43,0x13,
    0xAB,0x63,0x6A,0xDE,0x41,0xAB,0x0B,0x46,0x46,0x46,0x7A,0xDF,0xFF,0xFF,0xFF,0xFF,
    0xE3,0x41,0x32,0x1C,0x44,0xE9,0x13,0x6A,0xD4,0x13,0x41,0xAA,0xDF,0x7A,0xC5,0xE1,
    0x43,0x49,0xE0,0x34,0x7A,0xCF,0xE3,0xE6,0x43,0xF1,0x44,0x29,0xE0,0xDB,0xC0,0x27,
    0xE5,0x6A,0xDF,0x43,0x7A,0xC8,0xE7,0x41,0x30,0xAB,0x03,0x86,0x01,0x92,0x37,0x7A,
    0xC6,0xE7,0x41,0x7A,0xFA,0xE7,0x43,0xEA,0x44,0x7A,0xC1,0xE1,0xE6,0x43,0xE9,0x44,
    0x25,0xE0,0x7A,0xC6,0xE7,0x41,0x7A,0xFA,0xE7,0x43,0xEA,0x44,0x7A,0xC0,0xE7,0x43,
    0xE9,0x44,0x25,0xE0,0x92,0x10,0x7A,0xE1,0x44,0xE2,0x44,0xE3,0x44,0xE4,0x44,0xE5,
    0x44,0xE6,0x44,0xE7,0x44,0xE8,0x44,0xC1,0xD8,0x24,0x3E,0x92,0xFF,0x02,0x7A,0xCF,
    0xD7,0xE6,0x43,0xF1,0x44,0x7A,0xD0,0xE7,0x43,0x2A,0x2A,0x32,0xAB,0x03,0x42,0x5C,
    0x92,0x03,0x7A,0xC0,0xE1,0x43,0xD9,0x27,0x90,0x6A,0xDF,0x43,0x7A,0xC8,0xE7,0x41,
    0x32,0xAB,0x03,0x86,0x01,0x92,0x11,0x7A,0xC2,0x43,0x7A,0xE7,0x44,0x6A,0xC6,0x44,
    0x7A,0xC3,0x43,0x7A,0xE8,0x44,0x6A,0xC7,0x44,0xC1,0xD4,0x24,0x57,0x7A,0xC8,0xE1,
    0x43,0xE0,0x3A,0x02,0x7A,0xCF,0xE7,0xE6,0x43,0xF1,0x44,0x29,0xE0,0x7A,0xC7,0xE1,
    0x41,0x6A,0xD4,0x45,0x5A,0x25,0x36,0x46,0x46,0x46,0x46,0x7A,0xE9,0x44,0x7A,0xC0,
    0xE7,0x43,0x55,0x7A,0xEA,0x45,0x7A,0xE9,0x51,0x1C,0x43,0x6A,0xCA,0x44,0x1D,0x43,
    0x6A,0xCB,0x44,0x7A,0xC1,0xCA,0xE6,0x43,0xE9,0x44,0x7A,0xC1,0xE1,0x43,0x7A,0xCC,
    0xE0,0xE6,0x41,0x2C,0x42,0x7A,0xC5,0xE1,0x43,0x49,0xE0,0x34,0x7A,0xC1,0xCC,0xE6,
    0x43,0xE9,0x44,0x7A,0xC1,0xE1,0x43,0x2C,0x70,0x7A,0xCC,0x43,0x7A,0xCF,0x44,0x7A,
    0xCD,0x43,0x7A,0xCE,0x44,0x6A,0xCA,0x43,0xC1,0xCA,0x7A,0xE6,0x41,0xE9,0x45,0x2B,
    0xAE,0xEE,0x44,0x7A,0xC1,0xCA,0xE6,0x43,0xE9,0x44,0x7A,0xC1,0xE1,0x43,0x7A,0xCC,
    0xEC,0xE6,0x41,0x2C,0x42,0x7A,0xC5,0xE1,0x43,0x49,0xE0,0x34,0x7A,0xC1,0xCC,0xE6,
    0x43,0xE9,0x44,0x7A,0xC1,0xE1,0x43,0x2C,0x70,0x7A,0xCC,0x43,0x7A,0xCF,0x44,0x7A,
    0xCD,0x43,0x7A,0xCE,0x44,0x6A,0xCB,0x43,0xC1,0xCA,0x7A,0xE6,0x41,0xE9,0x45,0x2B,
    0xAE,0xED,0x44,0x02,
))

CFG_REFERENCE = bytes((     # Same ref. as memory.
    0x1D,   0x00,   0x58,   0x10,   0x10,   0x00,   0x0F,   0x20,   # 0-7
    0x00,   0xD0,   0x07,   0x00,   0x00,   0x08,   0xFF,   0x03,   # 8-15
    0x00,   0x24,   0x00,   0x00,   0x00,   0x01,   0x50,   0x30,   # 16-23
    0x73,   0x04,   0x50,   0x08,   0x5A,   0x00,   0x82,   0x08,   # 24-31
    0x08,   0x00,   0x47,   0x40,   0x00,   0x00,   0x00,   0x71,   # 32-39
    0x00,   0x00,   0x08,   0x00,   0x00,   0x00,   0x00,   0x01,   # 40-47
    0x00,   0x00,   0x00,   0x00,                                   # 48-51
))

# Based on ~60nF ref. cap. at PC0:1, two-wire sentor at PC4:5, 100Ohm res. at 
# PCAUX
CFG_DEPLOY = bytes((     # Same ref. as memory.
    0x1D,   # 0:    LOF, 60Hz.
    0x00,   # 1:    OX clock off.
    0xFA,   # 2:    10kOhm built-in discharge resistors for the compensation.
            # External discharge resistor on. 
    0x50,   # 3:    AUX_PD_DIS=1 (mandatory w/ ext discharge); RCHG_SEL=10kOhm kept (reverse of datasheet).
    0x10,   # 4: only internal compensation (external corrupted by the 
            # small external resistor), grounded
    0x00,   # 5:    Clock is OLF: 25-96kHz, but all values I measured were ~60kHz.
    0x31,   # 6:    Activate ports 0, 1, 4, 5.   
    0x01,   
    0x00,   # 7:8:  No averaging (C_AVRG = 1)                                   ***Averaging
    # Timings:
    0x57,
    0x02,
    0x00,   # 9:11: 0x000190 = 600 => CONV_TIME = 600/OLF ~ 10ms ~ 100Hz        ***Total cycle time
    0x0E,   # 12:   DISCHARGE_TIME+1 = 15/OLF ~ 250us                           ***Discharge time deadline
    0x08,   # 13:   Timer triggered. PG0 free to function as SSN.
    0x77,    
    0x00,   # 14:15:PRECHARGE_TIME+1 = 120/OLF ~ 2ms, vs. 
            # tau_pre ~ 66nF * 10kOhm = 0.66ms, C_FAKE = 0 (no cold reads)      ***Precharge time
    0x5A,   
    0x00,   # 16:17:FULLCHARGE_TIME+1 = 90/OLF ~ 12ms, vs. unknown small R;     ***Fullcharge time
            # not using internal cap.
    # Guards:
    0x00,   
    0x00,   # 18:19:I don't use wire guards, so no guards on on the chip side.
    # RDC:
    0x00,   # 20:   RDC Cycle time = 20μs
    0x01,   
    0x50,   # 21:22:No factor between CDC and RDC measurement rate; CDC
            # asynchronous triggering of RDC; RDC not averaged.
    0x30,   # 23:   No external thermometers (no RDC); Internal thermometers
            # activated; no cold reads.
    # Unknown
    0x73,   # 24:   AMS mandatory.
    0x04,   # 25:   AMS mandatory.
    0x50,   # 26:   AMS mandatory, Ref.; contradicts datasheet's 0x52
    # DSP + Watchdog
    0x08,   # 27:   DSP slow.
    0x5A,   # 28:   WD disabled.
    0x00,   # 29:   No start on pin of the DSP.
    0x82,   # 30:   Routine INTN to GP5; Trigger DSP by end of RDC.
    # DAC
    0x08,   # 31:   DAC use PDM at PI0
    0x08,   # 32:   DAC use PDM at PI1
    
    0x00,   # 33:   All PG ports are on output
    # Bandgap
    0x47,   # 34:   BG turned on by the DSP; No autostart at power on.
    0x40,   # 35:   Unknown.
    0x00,   # 36:   Not used.
    0x00,   # 37:   Not used.
    0x00,   # 38:   BG time, firmware defined (unknown).

    0x71,   # 39:   DAC sources for PI0, PI2.
    # Linearization
    0x00,   # 40:   Capacitance lin.
    0x00,   # 41:   Resistor lin.
    0x08,   # 42:   Result registers are only updated if previous value was read.
    0x00,   # 43:   Not used.
    0x00,   # 44:   Not used.
    0x00,   # 45:   Not used.
    0x00,   # 46:   Not used.
    # Runbit
    0x01,   # 47:   Runbit on (measuring continuously).
    # Memory
    0x00,   # 48:   Memory not locked.
    0x00,   # 49:   Serial number, lower bits.
    0x00,   # 50:   Serial number, upper bits.
    0x00,   # 51:   Ref., unused as per the datasheet.
))

# OLF = 60kHz per figure 8 in the datasheet.
# CFG26 is presumably buggy - the datasheet suggests 0x52, and here we have 0x50.
# In continuous measurement we might want bandgap permanently on (CFG33 5 -> 1).
# Also reduce C_AVRG (CFG7:8) and optimize CONV_TIME (CFG9:11).
# CFG34: might turn BG permanently on by 0x67 for measurement.
# CFG30:31,39 - monitoring.
# On chip linearization (CFG40:42) requires dedicated firmware image.
# RUNBIT (CFG47) must be turned off for reconfigurations, otherwise safe on e.g. 
# for continuous reading.
# May use CFG49:50 for logging, but probably useless.

 
# ---- low-level framing -------------------------------------------------------
def _op(op):
    try:
        cs(SSN_LISTEN); spi.write(bytes([op]))
    finally:
        cs(SSN_IDLE)
 
def _wr_cfg_burst(data, start=0):
    try:
        cs(SSN_LISTEN); spi.write(bytes([WR_CFG_HI, WR_CFG_LO | (start & MASK_6R)]) + bytes(data))
    finally:
        cs(SSN_IDLE)
 
def _rd_cfg(addr):
    rx = bytearray(3)
    try:
        cs(SSN_LISTEN); spi.write_readinto(bytes([RD_CFG_HI, RD_CFG_LO | (addr & MASK_6R), DUMMY]), rx)
    finally:
        cs(SSN_IDLE)
    return rx[2]
 
def _wr_mem(data, start=0):
    try:
        cs(SSN_LISTEN)
        spi.write(bytes([WR_MEM | ((start >> 8) & MASK_2R), start & MASK_BYTE]) + bytes(data))
    finally:
        cs(SSN_IDLE)
 
def _rd_mem(start, n):
    # 2 command bytes (op|hi, lo), then data trails like config read
    rx = bytearray(2 + n)
    try:
        cs(SSN_LISTEN)
        spi.write_readinto(bytes([RD_MEM | ((start >> 8) & MASK_2R), start & MASK_BYTE]) + bytes(n), rx)
    finally:
        cs(SSN_IDLE)
    return rx[2:2 + n]
 
def read_raw():
    n = 1 + RES_LEN + STAT_LEN  # opcode + 32 result + 3 status; data trails by 1
    rx = bytearray(n)
    try:
        cs(SSN_LISTEN); spi.write_readinto(bytes([0x40]) + bytes(n - 1), rx); 
    finally:
        cs(SSN_IDLE)
    return rx[1:1+RES_LEN], rx[1+RES_LEN:1+RES_LEN+STAT_LEN]
 
def _u32_le(b, i):
    k = RES_LEN // RES_N
    return int.from_bytes(b[i*k:i*k + k], 'little')

# ---- Interrupt utils ---------------------------------------------------------
# data-ready: INTN -> PG5 -> GP20, active low, holds low until results are read
intn = Pin(P_PG5, Pin.IN, Pin.PULL_UP)
_ready = False
def _intn_handler(pin):
    global _ready
    _ready = True
intn.irq(trigger=Pin.IRQ_FALLING, handler=_intn_handler)

def wait_ready(timeout_ms=500):
    global _ready
    t0 = time.ticks_ms()
    # level check too: INTN stays low until read, so if a conversion already
    # completed there's no new edge to catch — don't wait for one.
    while not (_ready or intn.value() == 0):
        if time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
            return False
    _ready = False
    return True

def _wait_low(timeout_ms=2000):
    t0 = time.ticks_ms()
    while intn.value() != 0:
        if time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
            return False
    return True

# ---- Bring-up ----------------------------------------------------------------
def bringup(verify_fw=True, custom_cfg=None):
    # Slave bring-up step 1
    _op(OP_POR);  time.sleep_ms(500)    # 500 is recommended by scioSense sample code.
    _op(OP_INIT); time.sleep_ms(10)     # Likewise.

    # Slave bring-up step 2
    _wr_mem(STANDARD_FW, 0)          # firmware -> SRAM
    if verify_fw:
        n = 64
        back = _rd_mem(0, n)
        ok = bytes(back) == STANDARD_FW[:n]
        print("fw verify (%d B): %s" % (n, "ok" if ok else "MISMATCH"))
        if not ok:
            print("  wrote:", " ".join("%02X" % x for x in STANDARD_FW[:16]))
            print("  read :", " ".join("%02X" % x for x in back[:16]))
    
    # Slave bring-up step 3
    cfg = bytearray(CFG_DEPLOY)
    if type(custom_cfg) in (dict,):
        for kw in custom_cfg.keys():
            cfg[kw] = custom_cfg[kw]
    _wr_cfg_burst(cfg, 0)

    # Slave bring-up step 4
    _op(OP_INIT); time.sleep_ms(10)
    _op(OP_CDC_START)
    
    # Spot-check a few config registers landed. That's just sample verificaiton
    # of important config.
    for a in (0x00, 0x02, 0x03, 0x04, 0x06, 0x09, 0x10, 0x12, 0x13, 0x1C, 0x22, 0x2F):
        print("  CFG%-2d = 0x%02X" % (a, _rd_cfg(a)))
 
def read_caps():
    res, st = read_raw()
    vals = []
    for i in range(RES_N):
        v = _u32_le(res, i); vals.append(v)
    return vals, st

def measure_olf(n_periods=300):
    """
    Measure f_OLF against the Pico crystal by timing timer-triggered conversions.
    Preconditions: bringup() done -> timer-triggered, conversions running, INTN live.
    Period = 2*CONV_TIME/f_OLF  ->  f_OLF = n_periods * 2 * CONV_TIME / dt.
    Counts boundary-to-boundary so INTN->read latency cancels (only its jitter
    remains, and that averages out). ~10 s at 60 kHz with the default.
    """
    c13 = _rd_cfg(0x0D)
    if ((c13 >> 2) & 0x07) != 2:                     # C_TRIG_SEL must be Timer(2)
        print("OLF: not timer-triggered (CFG13=0x%02X) -- run bringup() first" % c13)
        return None

    conv_time = (_rd_cfg(0x09) | (_rd_cfg(0x0A) << 8) | ((_rd_cfg(0x0B) & 0x7F) << 16))
    if conv_time == 0:
        print("OLF: CONV_TIME=0"); return None

    if not _wait_low():     # block until data-ready
        print("OLF: INTN stuck high -- not running?"); return None
    read_raw()                                       # clear INTN, align to boundary
    t0 = time.ticks_us()
    for _ in range(n_periods):
        if not _wait_low():
            print("OLF: conversion stalled at i<%d" % n_periods); return None
        read_raw()                                   # clear -> next conv re-asserts
    dt_us = time.ticks_diff(time.ticks_us(), t0)

    dt_s  = dt_us / 1_000_000
    f_olf = n_periods * 2 * conv_time / dt_s
    print("OLF: CONV_TIME=%d  N=%d  dt=%.3f s  T_conv=%.3f ms"
          % (conv_time, n_periods, dt_s, dt_s / n_periods * 1000))
    print("     f_OLF = %.0f Hz  (%.3f kHz)" % (f_olf, f_olf / 1000))
    return f_olf

def monitor(prd=1.0, ip=True, window=60.0):
    """Live view of ref(Res0)/sensor(Res1) + errors. Ctrl-C to stop.
    Chip free-runs; this just snapshots latest result each tick.
    prd - display rate, in seconds.
    ip - inplace
    Live view of active cap result registers + errors. Ctrl-C to stop.
    window - seconds; min/max and rail-count reflect only the last `window` s
             (rolling), so a startup fluke is forgotten. None/0 = whole run.
    """
    cport = _rd_cfg(0x06)
    active = [i for i in range(6) if cport & (1 << i)] or [0]
    NL = len(active) + 4
    t0 = time.ticks_ms()
    hist = {}; prev = {}
    win_ms = None if not window else int(window * 1000)
    winlbl = "all" if not window else ("%gs" % window)
    first = True
    try:
        while True:
            res, st = read_raw()
            s0, s1, s2 = st[0], st[1], st[2]
            now = time.ticks_ms()
            el = time.ticks_diff(now, t0) / 1000
            mm, ss = int(el) // 60, el % 60

            rows = []
            for i in active:
                v = _u32_le(res, i) / (1 << FPP)
                h = hist.setdefault(i, [])
                h.append((now, v))
                if win_ms is not None:                       # forget old samples
                    while h and time.ticks_diff(now, h[0][0]) > win_ms:
                        h.pop(0)
                vals = [x[1] for x in h]
                lo, hi = min(vals), max(vals)
                rails = sum(1 for x in vals if x >= 31.9)     # 0xFFFFFFFF sentinel
                p = prev.get(i)
                arr = "->" if p is None else ("up" if v-p > 1e-4 else
                                              "dn" if v-p < -1e-4 else "==")
                prev[i] = v
                rows.append("Res%d C%d  %.5f  %s  ~%.2f nF  [min %.4f max %.4f]  rail×%d"
                            % (i, i, v, arr, v * CREF_PF / 1000.0, lo, hi, rails))

            errs = []
            if s1 & 0x01: errs.append("COMB")
            if s1 & 0x02: errs.append("OVFL")
            if s1 & 0x04: errs.append("MUP")
            if s1 & 0x08: errs.append("RDC")
            for b in range(6):
                if s2 & (1 << b): errs.append("PC%d" % b)
            estr = "none" if not errs else " ".join(errs)
            mark = "" if not errs else "   <-- !!"

            lines = [
                "t=%02d:%04.1f   RUN=%d CDC=%d RDC_rdy=%d  win=%s  (Ctrl-C to stop)"
                    % (mm, ss, s0 & 1, (s0>>1)&1, (s0>>2)&1, winlbl),
            ] + rows + [
                "status      s0=0x%02X s1=0x%02X s2=0x%02X" % (s0, s1, s2),
                "errors      %s%s" % (estr, mark),
                "",
            ]
            if ip and not first:
                print("\x1b[%dA" % NL, end="")
            for ln in lines:
                print("\x1b[K" + ln)
            first = False
            time.sleep_ms(int(prd * 1000))
    except KeyboardInterrupt:
        print("\nstopped.")

def run_bringup(floating=True, custom_cfg=None, period_s=1.0, inplace=True):
    print("== bring-up ==")
    bringup(dply_cfg=floating, custom_cfg=custom_cfg)
    measure_olf()
    monitor(prd=period_s, ip=inplace)
    # prev = None
    # for k in range(5):
    #     if not wait_ready():
    #         print("  (INTN timeout)")
    #     print("== read %d ==" % (k + 1))
    #     v, st = read_caps()
        
    #     # print status:
    #     s0 = st[0]
    #     print(
    #         "STATUS_0:\n" \
    #         "RUNBIT=%d CDC_active=%d RDC_rdy=%d AUTOBOOT=%d "
    #         "CFGflag=%d WDG=%d" % (s0 & 1, (s0>>1)&1, (s0>>2)&1,
    #                             (s0>>4)&1, (s0>>6)&1, (s0>>7)&1)
    #     )
    #     for i in range(RES_N):
    #         ratio = v[i] / (1 << FPP)
    #         tag = "pF" if i < 6 else "(temp ratio)"
    #         print("  Res%d = 0x%08X  ratio=%.5f  ~%.4f %s"
    #             % (i, v[i], ratio, ratio * CREF_PF if i < 6 else ratio, tag))
    #     if prev is not None:
    #         print("changed vs prev:", v != prev)
            
    #     prev = v
    # Expect: Res0..2 near ratio 1.0 (~10 pF, the 3 floating pairs incl. ref),
    # Res3..5 ~0, Res6..7 = temperature ratios; values changing each read.
    # If Res still 0xFF-ish/frozen AND fw verify said MISMATCH -> firmware write
    # framing/bus problem. If fw verify ok but Res frozen -> trigger/config issue.


internal_discharge_cfg = {
    6:  0x01,                     # Activate only ref. ports.
    9:  0x70,   10: 0x17,   11: 0x00,   # 9:11: Total cycle 2*3000/OLF ~0.1sec
    12: 0x5A,   13: 0x0A,          # 12:13:   DISCHARGE_TIME+1 = 600/OLF ~ 10ms
    14: 0xC7,   15: 0x00,   # 14:15:PRECHARGE_TIME+1 = 200/OLF ~ 3.3ms, vs. tau_pre ~ 60nF * 10kOhm = 0.6ms, C_FAKE = 0 (no cold reads)
    16: 0xBB,   17: 0x02,   # 16:17:FULLCHARGE_TIME+1 = 700/OLF ~ 12ms, vs. unknown small R;
    # Guards:
    }

# {6: 0x11, 9: 0x20, 10: 0x03, 11: 0x00, 12: 0x5A, 13: 0x0A}

