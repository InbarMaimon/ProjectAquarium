from machine import Pin, SPI, ADC
import time

import cdc_tests as ct

# --- Constants: ---------------------------------------------------------------

# pins
MISO_PIN = 16
SSN_PIN = 17
SCK_PIN = 18
MOSI_PIN = 19
GP20 = 20
SPI_ID = 0

# on/off modes for listening to the chip
SSN_IDLE = 1
SSN_LISTEN = 0

# clock settings
CPOL_IDLE = 0
CPHA_SEC = 1

# baud rate
MAX_BAUD = int(20e6)
TEST_BAUD = int(1e6)

# basic handshake read test scheme
READ_TEST_INPUT = [0x7E, 0x00]

# read
RESULT_BYTES = 32                  # 8 registers × 4 bytes
CREF_PF = 10.0      # on-board ref cap PC0–PC1, in pF (only valid if external reference)
FPP = 27

# addresses
ADDR_STAT0 = 32
ADDR_STAT1 = 33
ADDR_STAT2 = 34
CFG_WD_DIS = 0x1C
CFG_RUNBIT = 0x2F

# opcodes
DO_RD_MEM = 0x20    # only leftmost 6 bits!
DO_WRT_MEM = 0xA0
DO_RD_CFG2 = 0x23
DO_RD_CFG1 = 0xC0
DO_WRT_CFG2 = 0xA3
DO_WRT_CFG1 = 0xC0
DO_RD_RES = 0x40    # only leftmost 2 bits!
DO_POR = 0x88       # exactly 1 byte
DO_INIT = 0x8A
MASK_2R = 0x03
MASK_6R = 0x3F
MASK_BYTE = 0xFF

# --- Settings: ----------------------------------------------------------------
spi = SPI(
    SPI_ID,
    baudrate=TEST_BAUD,
    polarity=CPOL_IDLE, phase=CPHA_SEC, firstbit=SPI.MSB,   # SPI mode 1
    sck=Pin(SCK_PIN), mosi=Pin(MOSI_PIN), miso=Pin(MISO_PIN)
    )

cs = Pin(SSN_PIN, Pin.OUT, value=SSN_IDLE)

# --- Helpers: -----------------------------------------------------------------

def rel_time_sec(t0):
    """
    t0 is in ms.
    """
    return (time.ticks_ms() - t0)/1000

# --- I/O: ---------------------------------------------------------------------

def send_opcode(op):
    try:
        cs(SSN_LISTEN)
        spi.write(bytes([op]));
    finally:
        cs(SSN_IDLE)
    return

def _rd_mem(addr):
    tx = bytes([DO_RD_MEM | ((addr>>8) & MASK_2R) , addr & MASK_BYTE, 0x00])   # read-config, addr, dummy
    rx = bytearray(len(tx))
    try:
        cs(SSN_LISTEN)
        spi.write_readinto(tx, rx)
    finally:
        cs(SSN_IDLE)
    return rx[-1]            # data clocks back on byte 3

def _wrt_mem(addr, data):
    tx = bytes([DO_WRT_MEM | ((addr>>8) & MASK_2R) , addr & MASK_BYTE, data & MASK_BYTE])   # read-config, addr, dummy
    try:
        cs(SSN_LISTEN)
        spi.write(tx)
    finally:
        cs(SSN_IDLE)
    return

def _rd_cfg(addr):
    tx = bytes([DO_RD_CFG2, DO_RD_CFG1 | (addr & MASK_6R), 0x00])   # read-config, addr, dummy
    rx = bytearray(len(tx))
    try:
        cs(SSN_LISTEN)
        spi.write_readinto(tx, rx)
    finally:
        cs(SSN_IDLE)
    return rx[-1]            # data clocks back on byte 3

def _wrt_cfg(addr, data):
    tx = bytes([DO_WRT_CFG2, DO_WRT_CFG1 | (addr & MASK_6R), data & MASK_BYTE])
    try:
        cs(SSN_LISTEN)
        spi.write(tx)
    finally:
        cs(SSN_IDLE)
    return

def read_status0():
    tx = bytes([DO_RD_RES | (ADDR_STAT0 & MASK_6R), 0x00])
    rx = bytearray(len(tx))
    try:
        cs(SSN_LISTEN)
        spi.write_readinto(tx, rx)
        print("rx_dir = ", rx)
        cs(SSN_IDLE)
        cs(SSN_LISTEN)
    finally:        
        cs(SSN_IDLE)
    return rx[-1]

def _read_results():
    cs(SSN_LISTEN)
    rx = bytearray(1 + RESULT_BYTES)
    spi.write_readinto(bytes([DO_RD_RES]) + bytes(RESULT_BYTES), rx)
    cs(SSN_IDLE)
    return rx[1:]                  # 32 bytes; reply trails opcode by one slot

def _results_u32(rx):               # rx = the 32-byte payload from read_results()
    return [int.from_bytes(rx[i*4:i*4+4], 'little') for i in range(8)]

# --- Tests: -------------------------------------------------------------------
def test_read():
    """
    That's the basic test from p. 71 in the datasheet.
    It is repeated here twice just to make us feel good with ourselves.

    Returns:
        rx[1] (expect 0x11)
    """
    cs(SSN_LISTEN)
    tx = bytes(READ_TEST_INPUT)
    rx = bytearray(len(tx))
    spi.write_readinto(tx, rx)  # 2nd TX byte arbitrary; chip returns 0x11 on it
    cs(SSN_IDLE)
    print("rx = ", rx)
    cs(SSN_LISTEN)
    tx = bytes(READ_TEST_INPUT)
    rx = bytearray(len(tx))
    spi.write_readinto(tx, rx)
    cs(SSN_IDLE)
    print("rx = ", rx)
    return rx[1]        


def test_read_status0():
    """
    Check whether we can trust direct addressing instead of incremental.
    """
    tx_dir = bytes([DO_RD_RES | (ADDR_STAT0 & MASK_6R), 0x00])
    rx_dir = bytearray(len(tx_dir))
    tx_inc = bytes([0x40]) + bytes(32 + 1)
    rx_inc = bytearray(1 + 32 + 1)          # opcode + 32 result + STATUS_0
    try:
        cs(SSN_LISTEN)
        spi.write_readinto(tx_dir, rx_dir)
        cs(SSN_IDLE)
        cs(SSN_LISTEN)
        spi.write_readinto(tx_inc, rx_inc)
        print("rx_dir = ", rx_dir)
        print("rx_inc = ", rx_inc)
        print("Last bytes agree: ", rx_dir[-1] == rx_inc[-1])
    finally:        
        cs(SSN_IDLE)
    return (rx_dir[-1], rx_inc[-1])


def idle_check():
    """
    Prints a status report of all enable bits: bits that relate to communication 
    channels being open/close, and other automatic processes's on/off state.
    """
    c1, c13, c28, c34, c47 = _rd_cfg(1), _rd_cfg(0x0D), _rd_cfg(CFG_WD_DIS), _rd_cfg(0x22), _rd_cfg(CFG_RUNBIT)
    stat = read_status0()
    print("CFG47 RUNBIT   :", c47 & 1,            "(idle=0)")
    print("CFG1  OX_RUN   :", c1 & 0x07,          "(idle=0)  OX_DIS:", (c1>>7)&1, "OX_STOP:", (c1>>3)&1)
    print("CFG34 AUTOSTART:", (c34>>4)&1,         "(idle=0)  BG_PERM:", (c34>>5)&1)
    print("CFG13 C_TRIG   :", (c13>>2)&0x07,      "(0=continuous)")
    print("CFG28 WD_DIS   :", hex(c28),           "(0x00=wd armed, 0x5A=off)")
    print("STAT0          :", hex(stat),
          "RUNBIT:", stat&1, "CDC_act:", (stat>>1)&1, "RDC_rdy:", (stat>>2)&1,
          "WDG:", (stat>>7)&1, "CFGflag:", (stat>>6)&1, "AUTOBOOT:", (stat>>4)&1
        )


def test_watchdog():
    """
    Checks how much time it takes for watchdog to clear the config volatile 
    state.
    """
    print("idle check 0")
    idle_check()
    print(_rd_cfg(addr=28))
    send_opcode(DO_POR)
    time.sleep_ms(50)
    _wrt_cfg(addr=1,data=1)
    for i in range(30):
        time.sleep_ms(2000)
        print(i+1,
              rel_time_sec(t0), '\n',
              "cfg1 = ", _rd_cfg(1),
              "status0 = ", read_status0()
              )
    print("idle check 1")
    idle_check()
    send_opcode(DO_POR)
    time.sleep_ms(50)
    _wrt_cfg(addr=1,data=1)
    time.sleep_ms(16000)
    print(
        rel_time_sec(t0), '\n',
        "cfg1 = ", _rd_cfg(1),
        "status0 = ", read_status0()
        )
    send_opcode(DO_POR)
    time.sleep_ms(50)
    _wrt_cfg(addr=1,data=1)
    for i in range(20):
        print(i,
              time.ticks_ms(), '\n',
              "cfg1 = ", _rd_cfg(1),
              "status0 = ", read_status0()
              )
        time.sleep_ms(1000*i)
    print("idle check 2")
    idle_check()
    send_opcode(DO_POR)
    time.sleep_ms(50)
    _wrt_cfg(addr=28, data=0x5A)
    _wrt_cfg(1,1)
    for i in range(20):
        print(i,
            time.ticks_ms(), '\n'
            "cfg1 = ",_rd_cfg(1), "cfg28 = ", _rd_cfg(28),
            "status0 = ", read_status0()
            )
        time.sleep_ms(1000*i)
    _wrt_cfg(addr=28, data=0x00)
    print("idle check 3")
    idle_check()
    print("end of test.")


def op_test():
    _wrt_cfg(CFG_RUNBIT, 0x00)   # RUNBIT = 0 : protected, for safe config
    send_opcode(DO_INIT)        # Initialize
    time.sleep_ms(10)
    send_opcode(0x8C)        # CDC start
    time.sleep_ms(50)
    a = _results_u32(_read_results())
    time.sleep_ms(50)
    b = _results_u32(_read_results())
    print(a)
    print(b)
    print("changing:", a != b)
    print("CFG1 OX_RUN:", hex(_rd_cfg(0x01)))
    print("CFG34 BG:", hex(_rd_cfg(0x22)))
    _wrt_cfg(0x01, 0x01)   # CFG1: OX_RUN = 1 (permanent)
    _wrt_cfg(0x22, 0x20)   # CFG34: BG_PERM = 1 (D5)
    print("CFG1 OX_RUN:", hex(_rd_cfg(0x01)))
    print("CFG34 BG:", hex(_rd_cfg(0x22)))
    send_opcode(DO_INIT)        # Initialize
    try:
        _wrt_cfg(CFG_RUNBIT, 0x01)    # CFG47 RUNBIT = 1  → release protection, allow run
        time.sleep_ms(10)
        # # send_opcode(0x8C)        # CDC start
        # time.sleep_ms(50)
        a = _results_u32(_read_results())
        time.sleep_ms(50)
        b = _results_u32(_read_results())
        print(a)
        print(b)
        print("changing:", a != b)
        print("CFG1 OX_RUN:", hex(_rd_cfg(0x01)))
        print("CFG34 BG:", hex(_rd_cfg(0x22)))
    finally:
        _wrt_cfg(CFG_RUNBIT, 0x00)    # CFG47 RUNBIT = 1  → release protection, allow run    
        _wrt_cfg(0x01, 0x00)   # CFG1: OX_RUN = 1 (permanent)
        _wrt_cfg(0x22, 0x00)   # CFG34: BG_PERM = 0 (D5)
        print("CFG1 OX_RUN:", hex(_rd_cfg(0x01)))
        print("CFG34 BG:", hex(_rd_cfg(0x22)))

# --- further tests, not tried: ------------------------------------------------
def _cfgval(a):
    v = _rd_cfg(a)
    return v[-1] if isinstance(v, (bytes, bytearray)) else v & 0xFF

def _stat0():                                  # gold-standard: auto-increment, byte 33
    rx = bytearray(34)
    try:
        cs(SSN_LISTEN); spi.write_readinto(bytes([0x40]) + bytes(33), rx)
    finally:
        cs(SSN_IDLE)
    return rx[33]

def _seed_config():                            # POR -> known accepting state -> write canaries
    send_opcode(0x88); time.sleep_ms(50)       # POR (+ autoboot recall of blank FLASH)
    _wrt_cfg(0x1C, 0x5A)                  # CFG28 WD_DIS = watchdog off (first)
    _wrt_cfg(0x01, 0x01)                  # CFG1  OX_RUN = 1  (canary)
    c28, c1, s0 = _cfgval(0x1C), _cfgval(0x01), _stat0()
    print("  seeded : cfg28=%s cfg1=%s stat0=%s" % (hex(c28), hex(c1), hex(s0)))
    return c28 == 0x5A and c1 == 0x01

def test_recall():
    print("test_recall:")
    if not _seed_config():
        print("  ABORT: seed didn't take (write window issue) — re-run"); return
    _wrt_cfg(0x36, 0x59)                  # CFG54 MEM_CTRL = recall-enable (arms 0x99)
    send_opcode(0x99)                          # nv_recall: FLASH -> SRAM
    time.sleep_ms(20)
    c28, c1, s0 = _cfgval(0x1C), _cfgval(0x01), _stat0()
    print("  after  : cfg28=%s cfg1=%s stat0=%s" % (hex(c28), hex(c1), hex(s0)))
    if c28 == 0x00 and c1 == 0x00:
        print("  VERDICT: recall OVERWROTE volatile config with blank FLASH. Confirmed.")
    elif c28 == 0x5A and c1 == 0x01:
        print("  VERDICT: recall left volatile config intact (gated/no-op or non-destructive).")
    else:
        print("  VERDICT: partial/unexpected — inspect.")

def test_init():
    print("test_init:")
    if not _seed_config():
        print("  ABORT: seed didn't take (write window issue) — re-run"); return
    send_opcode(0x8A)                          # Initialize
    time.sleep_ms(20)
    c28, c1, s0 = _cfgval(0x1C), _cfgval(0x01), _stat0()
    print("  after  : cfg28=%s cfg1=%s stat0=%s" % (hex(c28), hex(c1), hex(s0)))
    if c28 == 0x00 and c1 == 0x00:
        print("  VERDICT: 0x8A recalled NVRAM over config (wipes it). Must run BEFORE manual config.")
    elif c28 == 0x5A and c1 == 0x01:
        print("  VERDICT: 0x8A left config intact. Datasheet 'copies NVRAM' does NOT apply to the opcode.")
    else:
        print("  VERDICT: partial/unexpected — inspect.")

def test_recall_and_init():
    test_recall(); print(); test_init()

def flash_shape():
    send_opcode(0x88); time.sleep_ms(50)
    def rdm(a):
        tx = bytes([0x20 | ((a>>8)&3), a & 0xFF, 0x00]); rx = bytearray(3)
        try: cs(SSN_LISTEN); spi.write_readinto(tx, rx)
        finally: cs(SSN_IDLE)
        return rx[2]
    mem = bytes(rdm(a) for a in range(1024))
    nz = [a for a,v in enumerate(mem) if v]
    print("nonzero bytes:", len(nz), "/1024")
    print("first 16 nonzero addrs:", nz[:16])
    print("fw region 0..703 nonzero:", sum(1 for a in nz if a<=703))
    print("trim 1022..1023:", hex(mem[1022]), hex(mem[1023]))
    print("first 32 bytes:", mem[:32].hex())
    return mem

def probe_R4(c2, c3):
    if ct._rd_cfg(16) == 0 and ct._rd_cfg(14) == 0:
        print("config blank -- run bringup() first"); return None
    _wrt_cfg(0x2F, 0x00)
    ct._wr_cfg_burst(bytes([c2, c3]), 2)
    ct._op(ct.OP_INIT)
    _wrt_cfg(0x2F, 0x01)
    ct._op(ct.OP_CDC_START)
    time.sleep_ms(200)
    return ct._u32_le(ct.read_raw()[0], 0)

def probe_int():
    _wrt_cfg(0x2F, 0x00)
    ct._wr_cfg_burst(bytes([0x58, 0x11]), 2)   # internal 90k, EXT off
    _wrt_cfg(0x0C, 0xFF)                        # CFG12 DISCHARGE_TIME=255 -> ~4.1ms... still short
    _wrt_cfg(0x0D, 0x0B)                        # CFG13: DISCHARGE<9:8>=3 (0x08|0x03) -> 1023 -> ~16.5ms
    _wrt_cfg(0x2F, 0x01)
    ct._op(ct.OP_INIT); ct._op(ct.OP_CDC_START)
    time.sleep_ms(300)
    r,s = ct.read_raw()
    print("Res0=%08X s2=%02X"%(ct._u32_le(r,0), s[2]))

def probe_pcaux_load():
    # internal 90k discharge, long deadline so internal path completes and TDC just
    # saturates (60nF too slow for ~20us range) -> baseline FFFFFFFF, s2=00.
    # ONLY difference is CFG3 bit1 RDCHG_EXT_PERM (permanent PCAUX connect).
    def _one(c3, tag):
        _wrt_cfg(0x2F, 0x00)
        ct._wr_cfg_burst(bytes([0x58, c3]), 2)      # CFG2=0x58: int on, timed-ext off
        _wrt_cfg(0x0C, 0xFF); _wrt_cfg(0x0D, 0x0B)  # DISCHARGE_TIME=1023 (~16.5ms), timer kept
        _wrt_cfg(0x2F, 0x01)
        ct._op(ct.OP_INIT); ct._op(ct.OP_CDC_START)
        time.sleep_ms(300)
        r, s = ct.read_raw()
        print("%s CFG3=%s Res0=%08X s2=%02X" % (tag, hex(c3), ct._u32_le(r, 0), s[2]))
    _one(0x51, "PERM=0 base:")
    _one(0x53, "PERM=1 shnt:")

def watch_pcaux(pin=28, n=20000):
    a = ADC(pin)
    lo = 65535; hi = 0
    for _ in range(n):
        v = a.read_u16()
        lo = min(lo,v); hi = max(hi,v)
    print("ADC%d span: lo=%d hi=%d delta=%d (~%.3f V)" % (pin-26, lo, hi, hi-lo, (hi-lo)*3.3/65535))


def probe_pcaux_passive():
    ct._op(ct.OP_POR); time.sleep_ms(50)     # idle chip -> PCAUX High-Z, do NOT start CDC
    g = Pin(28, Pin.IN, Pin.PULL_UP)         # weak pull-up onto PCAUX
    time.sleep_ms(2)
    print("PCAUX:", g.value())
    Pin(28, Pin.IN)        # no pull — clears the pull-up
    time.sleep_ms(2)
