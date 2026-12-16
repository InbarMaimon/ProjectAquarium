"""
PCap04 driver: SPI framing, result decoding, and device lifecycle.

An instance owns its peripheral (SPI, SSN, INTN) from construction onward;
deinit() releases the bus but keeps the handles, so the attributes are never
None and nothing needs to check them. Come through get(): a second instance
would re-claim SPI0 and arm a second IRQ on the same pin.

It also holds the *intended* config image, so that what was meant and what the
chip holds are separately addressable and diffable -- see write_cfg, wr_cfg,
cfg_actual, verify_cfg. Register writes that bypass those desync the two.

Depends on config.py. Other modules import constants and helpers from here but
share no mutable state with it: pass the instance.

    from cdc.pcap import get
    p = get(); p.bringup()

The chip has no stop opcode: measurement is halted by clearing RUNBIT (CFG47).

Firmware + config blobs and the bring-up sequence are taken verbatim from the
ScioSense reference, sciosense/pcap04-sample-code/PCap04_Sample_Code/Core/Src/main.c
in github (standard_fw[548], standard_cfg_bytewise[52]).
Compare also the datasheet, p. 105 bring-up procedure, under System Reset.
"""
import time, uctypes, math

from machine import Pin, SPI

from . import config as cfg
from comm.link import setup as link_setup

# ---- Constants: --------------------------------------------------------------
BYTE_SIZE   = 8         # In bits.
PC_ADD_SIZE = 6

# Timing
DELAY_LISTEN = 1

# SPI protocol
OP_POR       = 0x88     # power-on reset
OP_INIT      = 0x8A     # reinitialize front end + DSP (does NOT recall NVRAM)
OP_CDC_START = 0x8C
OP_RDC_START = 0x8E
OP_DSP_TRIG  = 0x8D
OP_TEST_READ = 0x7E     # returns 0x11 if the link is sane
TEST_READ_OK = 0x11
WR_MEM,    RD_MEM    = 0xA0, 0x20   # 6-bit op + 10-bit address
WR_CFG_HI, RD_CFG_HI = 0xA3, 0x23
CFG_ADDR_BASE        = 0xC0         # address byte = 0xC0 | (addr & 0x3F)
RD_RES               = 0x40         # result RAM, 6-bit op + 6-bit address

# pin states
INTN_LOW = 0

# addresses
ADDR_STAT0 = 32         # result-RAM address of STATUS_0
ADDR_STAT1 = 33         # result-RAM address of STATUS_1
ADDR_STAT2 = 34         # result-RAM address of STATUS_2

# masks
LOW_2B   = const(0x03)
LOW_6B   = const(0x3F)
LOW_7B   = const(0x7F)
LOW_BYTE = const(0xFF)
# STATUS_0 bits 7:5 -- POR_Flag_Wdog, POR_Flag_Config, POR_CDC_DSP_COLL. Each
# means a reset occurred and volatile config is gone. No opcode is involved, so
# the chip announcing one of these is the only notice the host ever gets.
STAT0_RESET_MASK = 0xE0

# states
SSN_LISTEN, SSN_IDLE = 0, 1
RUNBIT_ON = 0x01
RUNBIT_OFF = 0x00

# messages
DUMMY    = const(0x00)

# sizes
RES_N    = 8            # result registers
RES_LEN  = 32           # bytes, 4 per result
STAT_LEN = 3            # bytes
CFG_LEN  = 52           # writable config registers, CFG0..CFG51

# registers
REG_RUNBIT = 47
# Registers worth reading back after every bring-up: the ones the measurement
# depends on. Landmark prints are not proof; a diff is.
# RUNBIT (0x2F) is deliberately absent: it is run state, not configuration.
# bringdown() clears it on the chip without touching the image, so including it
# here would report a mismatch every time the chip is legitimately stopped.
# Use running() for that.
LANDMARKS = (0x00, 0x02, 0x03, 0x04, 0x06, 0x09, 0x0A, 0x0B,
             0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11, 0x1C, 0x22)

# --- Classes: -----------------------------------------------------------------
class PcapError(Exception):
    pass


class Pcap:
    """One instance per physical chip. Constructing claims SPI0 and GP20."""
    spi: SPI
    cs: Pin
    intn: Pin

    def __init__(self, output=None, image=None, override=None, verbose=True):
        self._ready = False
        self._live = False
            # Set by any POR: the chip's config is then blank and self.cfg is a
            # fiction until the next write_cfg(). verify_cfg() refuses while set.
        self._dirty = True
            # A flag that tracks whether there was a reset lately, so that the
            # config on the chip is blank/wanting.
        self.cfg = self._merge(image if image is not None else cfg.CFG_DEPLOY,
                               override)
            # self.cfg is the intended register image.
        self._pc    = 0     
            # functionally a cfg.RES_N long bitfield, where each 
            # bit designates an active port in the CDC.

        self.on = False

        # timeout (ms):
        self.to = 2000

        # export loop
        self.ex_t   = 0         # time since export began
        self.ex_T   = math.inf  # export duration
        self.abort = False      # export stop flag

        # verbosity
        self.verbose = verbose

        self.own()

    # ---- peripheral ownership ------------------------------------------------
    def own(self):
        """Idempotent: safe to call twice, will not arm a second IRQ."""
        if self._live:
            return self
        self.spi = SPI(
            cfg.SPI_ID,             # The controller might have more than one 
                # SPI port set. The pico 2 has two.
            baudrate=cfg.SPI_BAUD,  # Data transfer rate, in bits.
            polarity=cfg.SPI_POLARITY,  # Value of serial clock port when idle.
            phase=cfg.SPI_PHASE,    # Data is expected when serial clock 
                # 0->1 or 1->0.
            firstbit=SPI.MSB,       # Most significat bit first on transmission.
            sck=Pin(cfg.PIN_SCK),   # Serial clock - steady square wave for 
                # logic/data synchronization.
            mosi=Pin(cfg.PIN_MOSI), # Master out slave in - controller's output.
            miso=Pin(cfg.PIN_MISO)  # Master in slave out - controller's input.
            )
        self.cs     = Pin(cfg.PIN_SSN, Pin.OUT, value=SSN_IDLE)
        self.intn   = Pin(cfg.PIN_INTN, Pin.IN, Pin.PULL_UP)
        self._ready = False
        # Bound method allocated once here, not inside the handler:
        self.intn.irq(trigger=Pin.IRQ_FALLING, handler=self._on_intn)
        # Set active flag
        self._live  = True
        # Set active ports field:
        self.pc = 0
        return self

    def deown(self):
        """Release the bus and disarm the IRQ. Does not touch the chip."""
        if not self._live:
            return self
        self.intn.irq(handler=None)
        self.spi.deinit()
        self._live = False
        self.pc = 0
        return self

    # ---- helpers -------------------------------------------------------------
    def run_por(self):
        self.op(OP_POR)
        time.sleep_ms(500)

    @property
    def pc(self):
        """Getter: Called when you access 'device.pc'
        """
        return self._pc

    @pc.setter
    def pc(self, value):
        """Setter: Called when you assign 'device.pc = val'"""
        # Automatically clamp or validate values.
        self._pc = value

    # ---- framing -------------------------------------------------------------
    def op(self, opcode):
        try:
            self.cs(SSN_LISTEN)
            self.spi.write(bytes([opcode]))
        finally:
            self.cs(SSN_IDLE)
        if opcode == OP_POR:
            # Volatile config is gone; the intended image no longer describes
            # the chip.
            self._dirty = True

    def test_read(self):
        """Link check. 0x11 ok; 0x88 endian swap; 0xEE inverted; 0x77 both."""
        rx = bytearray(2)
        try:
            self.cs(SSN_LISTEN)
            self.spi.write_readinto(bytes([OP_TEST_READ, DUMMY]), rx)
        finally:
            self.cs(SSN_IDLE)
        return rx[-1]

    def wr_mem(self, data, start=0):
        try:
            self.cs(SSN_LISTEN)
            self.spi.write(bytes([WR_MEM | ((start >> 8) & LOW_2B),
                                  start & LOW_BYTE]) + bytes(data))
        finally:
            self.cs(SSN_IDLE)

    def rd_mem(self, start, n):
        rx = bytearray(2 + n)
        try:
            self.cs(SSN_LISTEN)
            self.spi.write_readinto(bytes([RD_MEM | ((start >> 8) & LOW_2B),
                                           start & LOW_BYTE]) + bytes(n), rx)
        finally:
            self.cs(SSN_IDLE)
        return rx[2:2 + n]
    
    def wr_cfg_burst(self, data:bytes, start=0):
        try:
            self.cs(SSN_LISTEN)
            self.spi.write(bytes([WR_CFG_HI, CFG_ADDR_BASE | (start & LOW_6B)])
                           + data)
        finally:
            self.cs(SSN_IDLE)

    def rd_cfg(self, addr):
        rx = bytearray(3)
        try:
            self.cs(SSN_LISTEN)
            self.spi.write_readinto(
                bytes([RD_CFG_HI, CFG_ADDR_BASE | (addr & LOW_6B), DUMMY]), rx)
        finally:
            self.cs(SSN_IDLE)
        return rx[-1]

    def rd_res(self, addr):
        """One byte from result RAM by direct address: 0..31 are the four bytes
        of each of Res0..Res7, 32/33/34 are STATUS_0/1/2. read_raw() is the
        normal path; this exists to cross-check its auto-increment."""
        rx = bytearray(2)
        try:
            self.cs(SSN_LISTEN)
            self.spi.write_readinto(bytes([RD_RES | (addr & LOW_6B), DUMMY]), rx)
        finally:
            self.cs(SSN_IDLE)
        if addr == ADDR_STAT0 and rx[1] & STAT0_RESET_MASK:
            self._dirty = True
        return rx[1]

    # ---- Results -------------------------------------------------------------
    def read_raw(self):
        """(32 result bytes, 3 status bytes). Reading clears INTN."""
        n = RES_LEN + STAT_LEN          # opcode + payload; data trails by 1
        rx = bytearray(n+1)
        try:
            self.cs(SSN_LISTEN)
            self.spi.write_readinto(bytes([RD_RES]) + bytes(n), rx)
        finally:
            self.cs(SSN_IDLE)

        res = rx[1:1 + RES_LEN]                     # 32 result registers
        st = rx[1 + RES_LEN:1 + RES_LEN + STAT_LEN] # 3 status registers
        if st[0] & STAT0_RESET_MASK:
            # A watchdog or config-triggered reset wipes the chip without any
            # opcode from us. Checked here so that every path that reads results
            # also notices.
            self._dirty = True


        return res, st

    def read_results(self):
        """(ratios, status): 8 floats, C_sense/C_ref. FULL_SCALE means OVFL."""
        res, st = self.read_raw()
        scale = float(1 << cfg.FPP)
        return [u32_le(res, i) / scale for i in range(RES_N)], st

    def read_caps(self):
        """(pF, status) for the 6 cap ports. Absolute values inherit CREF_PF."""
        vals, st = self.read_results()
        return [v * cfg.CREF_PF for v in vals[:6]], st

    def active_ports(self):
        c = self.rd_cfg(0x06)
        return [i for i in range(6) if c & (1 << i)]

    # ---- Data-ready ----------------------------------------------------------
    def _on_intn(self, pin):
        self._ready = True

    def wait_ready(self, wait=DELAY_LISTEN, timeout=None):
        """
        INTN stays low until read, so a level check is needed as well as the
        edge: if a conversion already completed there is no new edge to catch.
        """
        if timeout is None:
            timeout = self.to
        t0 = time.ticks_ms()
        while not (self._ready or self.intn.value() == INTN_LOW):
            if time.ticks_diff(time.ticks_ms(), t0) > timeout:
                return False
            time.sleep(wait)
        self._ready = False
        return True

    def wait_low(self, timeout=None):
        """Poll until INTN is low (a result set is waiting); False on timeout.

        Ignores and does not clear the latched _ready flag, so
        it is safe between read_raw() calls that never go through wait_ready().
        """
        if timeout is None:
            timeout = self.to
        t0 = time.ticks_ms()
        while self.intn.value() != INTN_LOW:
            if time.ticks_diff(time.ticks_ms(), t0) > timeout:
                return False
        return True

    # ---- config --------------------------------------------------------------
    @staticmethod
    def _merge(image, override):
        buf = bytearray(image)
        if len(buf) != CFG_LEN:
            raise PcapError("config image is %d B, expected %d"
                            % (len(buf), CFG_LEN))
        if override is None:
            return buf
        if not isinstance(override, dict):
            raise TypeError("overrides must be a dict {addr: byte}, got %s "
                            "-- a trailing comma makes it a tuple"
                            % type(override).__name__)
        for addr, val in override.items():
            if not 0 <= addr < CFG_LEN:
                raise PcapError("override address %r out of range" % (addr,))
            if not 0 <= val <= 0xFF:
                raise PcapError("override CFG%d = %r is not a byte" % (addr, val))
            buf[addr] = val
        return buf

    def write_cfg(self, image=None, override=None):
        """Set the intended image and burst it to the chip.

        RUNBIT goes last. The datasheet's System Reset procedure requires it
        (step 3: "Register 47 with the RUNBIT has to be the last one in
        order"), and a single 0..51 burst would instead start the front end at
        byte 47 and then write 48..51 to a running chip.
        """
        if image is not None or override is not None:
            base = self.cfg if image is None else image
            self.cfg = self._merge(base, override)
        self.wr_cfg_burst(bytes([0x00]), REG_RUNBIT)     # stop before writing
        self.wr_cfg_burst(bytes(self.cfg[0:REG_RUNBIT]), 0)                    # 0..46
        self.wr_cfg_burst(bytes(self.cfg[REG_RUNBIT + 1:]), REG_RUNBIT + 1)    # 48..51
        self.wr_cfg_burst(bytes(self.cfg[REG_RUNBIT:REG_RUNBIT + 1]), REG_RUNBIT)
        self._dirty = False
        return self.cfg
    
    def wr_cfg(self, addr, val):
        """Write one register and keep the intended image in step. Addresses at
        or above CFG_LEN (e.g. MEM_CTRL, 54) are outside the image and are
        written through without being recorded."""
        self.wr_cfg_burst(bytes([val & LOW_BYTE]), addr)
        if 0 <= addr < CFG_LEN:
            self.cfg[addr] = val & LOW_BYTE

    def cfg_actual(self, addrs=None):
        """{addr: byte} read back from the chip."""
        if addrs is None:
            addrs = range(CFG_LEN)
        return dict((a, self.rd_cfg(a)) for a in addrs)

    def verify_cfg(self, addrs=None):
        """Diff intended against actual. Returns [(addr, want, got)]."""
        if addrs is None:
            addrs = LANDMARKS
        if self._dirty:
            print("  cfg verify skipped: chip was reset since the last "
                  "write_cfg() (POR opcode, watchdog, or config "
                  "interference) -- the intended image does not describe it")
            return None
        bad = [(a, self.cfg[a], g)
               for a, g in sorted(self.cfg_actual(addrs).items())
               if g != self.cfg[a]]
        if self.verbose:
            if bad:
                for a, want, got in bad:
                    print("  CFG%-2d MISMATCH want 0x%02X got 0x%02X"
                          % (a, want, got))
            else:
                print("  cfg verify (%d regs): ok" % len(tuple(addrs)))
        return bad

    def conv_time(self):
        """CONV_TIME, 23 bits over CFG9:11, little-endian."""
        return (self.rd_cfg(9) | (self.rd_cfg(10) << 8)
                | ((self.rd_cfg(11) & LOW_7B) << 16))

    def status(self):
        _, st = self.read_raw()
        return st

    def was_reset(self):
        """True if the chip reports a reset since the last write_cfg().

        Covers watchdog and config-interference resets, which leave no other
        trace: the instance's intended image is stale and verify_cfg() will
        refuse until the config is rewritten.
        """
        self.status()                   # refreshes _dirty via read_raw
        return self._dirty

    def running(self):
        return bool(self.rd_cfg(REG_RUNBIT) & 0x01)

    # ---- lifecycle -----------------------------------------------------------
    def bringup(self, override=None, verify_cfg=True):
        """POR -> INIT -> firmware to SRAM -> config -> INIT -> CDC_START.

        PCap04 bring-up: load firmware into SRAM, configure, run, read the 3
        on-board 10 pF floating caps.
        Pico 2 / RP2350, SPI0, mode 1, MSB-first, 1 MHz.

        NVRAM on this board is blank, so the firmware is pushed to volatile SRAM
        every boot.

        note: INIT is run after config -- it reinitializes the
        front end/processor; it does not recall NVRAM, that's NV_RECALL 0x99
        """
        image=cfg.CFG_DEPLOY

        self.own()

        self.bringdown()
        
        if image is not None or override is not None:
            # Base on the instance's own image, not the module default: an
            # image passed to the constructor must survive a bringup().
            self.cfg = self._merge(
                self.cfg if image is None else image, override)

        self.run_por()         # vendor sample code value
        self.op(OP_INIT)
        time.sleep_ms(10)

        self.wr_mem(cfg.STANDARD_FW, 0)
        if not self.verify_fw(n=len(cfg.STANDARD_FW)):
            raise PcapError("firmware readback mismatch -- SPI framing or bus")

        self.write_cfg()

        self.op(OP_INIT)
        time.sleep_ms(10)
        self.op(OP_CDC_START)

        if verify_cfg:
            self.verify_cfg()

        self.on = True

        # Populate self.pc
        c = self.cfg[23]
        ref = bool(c & 0x50)    # PT0REF or internal reference; UNVERIFIED!
        pt1_on  = (ref and bool(c & 0x80)) << 6
        ptinternal_on = (ref and bool(c & 0x20)) << 7
        self.pc = (self.cfg[6] & 0x3F) #| pt1_on | ptinternal_on

        return self

    def verify_fw(self, n=64):
        back = bytes(self.rd_mem(0, n))
        ok = (back == cfg.STANDARD_FW[:n])
        if self.verbose:
            print("  fw verify (%d B): %s" % (n, "ok" if ok else "MISMATCH"))
            if not ok:
                print("    wrote:", " ".join("%02X" % x
                                             for x in cfg.STANDARD_FW[:16]))
                print("    read :", " ".join("%02X" % x for x in back[:16]))
        return ok

    def is_ok(self):
        v = self.test_read()
        return (v == TEST_READ_OK)


    def bringdown(self, release=False):
        """Stop conversions. There is no stop opcode: clear RUNBIT.

        The intended image is NOT modified. RUNBIT is run state, and zeroing it
        in the image would make the next write_cfg() burst a permanently
        disabled front end -- every later bringup() would inherit it.
        """
        self.wr_cfg_burst(bytes([RUNBIT_OFF]), REG_RUNBIT)
        self.on = False
        if release:
            self.deown()
        return self

    def restart(self):
        """Reconfigure and restart without a POR. Use after editing self.cfg."""
        self.bringdown()
        self.write_cfg()
        self.op(OP_INIT)
        time.sleep_ms(10)
        self.op(OP_CDC_START)
        return self

    def recover(self):
        """Full reset. Checks the link first, so a dead bus is not reported as
        a bad configuration."""
        self.deown()
        self.own()
        tr = self.test_read()
        if tr != TEST_READ_OK:
            raise PcapError("link check returned 0x%02X (expected 0x%02X): "
                            "0x88 endian swap, 0xEE inverted, 0x77 both" % (tr, TEST_READ_OK))
        return self.bringup()

    # --- Export: ------------------------------------------------------------------

    def export_loop(self, duration=None):
        """
        Runs pcap.bringdown at termination.
        """
        if duration is not None:
            self.ex_T   = duration
        usb_data    = link_setup()
        iter = [(self.pc >> i) & 1 for i in range(cfg.RES_N)]
        try:
            _rx = bytearray(1 + cfg.RES_SIZE)
            _mv = memoryview(_rx)
            t0 = time.ticks_ms()
            while not self.abort:
                self.ex_t = time.ticks_diff(time.ticks_ms(), t0)
                if self.ex_t > self.ex_T:
                    break
                if not self.wait_low():
                    raise RuntimeError(
                        "MCU export loop failed because INTN is stuck "
                        "high. The PCap might be not converting.")
                for i in range(BYTE_SIZE):
                    try:
                        self.cs(SSN_LISTEN)
                        if iter[i]:
                            head_add = i*4
                            self.spi.write_readinto(
                                bytes([RD_RES | head_add]) + bytes(cfg.RES_SIZE),
                                _rx
                                )
                            off = usb_data.write(_mv[1:])
                            while off < cfg.RES_SIZE:
                                off += usb_data.write(_mv[1+off:])
                    finally:
                        self.cs(SSN_IDLE)
                      
        finally:
            self.bringdown()
        return

def u32_le(buf, i):
    k = RES_LEN // RES_N
    return int.from_bytes(buf[i * k:i * k + k], 'little')


# ---- singleton accessor ------------------------------------------------------
# Constructing a second Pcap would re-claim SPI0 and arm a second IRQ on the
# same pin: two objects driving one chip. In the REPL, always come through get().
_inst = None


def get(**kw):
    global _inst
    if _inst is None:
        _inst = Pcap(**kw)
    elif kw:
        raise PcapError("instance already exists; use p.write_cfg() to change "
                        "config, or release() first")
    return _inst


def release():
    global _inst
    if _inst is not None:
        _inst.deown()
        _inst = None

