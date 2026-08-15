"""A module to handle ADC operation and ADC to USB endpoint communication.
Assumes the chip is RP2350, not RP2040.

Rate arithmetic:
    sample period    = max(96, div_int+1) / 48e6      (96-cycle conversion floor)
    segment interval = seg_samples * sample period
    required rate    = FRAME_LEN / segment interval
Transport binds before the ADC does: ~795 kB/s ~= 400 kS/s against a 500 kS/s
silicon ceiling.

ring_size is a 4-bit DMA field, so buf_bits <= 15 and therefore
seg_blen <= 15 - PAYLOAD_BLEN. At txbuf 8204 that caps seg_blen at 2.
Raising txbuf buys transport headroom and spends segment tolerance, one for one.
"""

import uctypes
from link import usb_data
from array import array
import time
import gc
import uctypes
import math

import rp2
import machine as mcn
import binascii

import link

# --- Constants ----------------------------------------------------------------
# pins
PIN_ADC_A = 26
PIN_ADC_B = 27
PIN_ADC_C = 28

# TRANS_COUNT MODE field (RP2350 only)
MODE_NORMAL       = 0x0 << 28
MODE_TRIGGER_SELF = 0x1 << 28
COUNT_MASK        = 0x0FFFFFFF

# time
ADC_FS_SRC  = 48e6      # Clock frequency required by the ADC.
ADC_NCYCL   = 96        # Number of clock cycles it takes to complete and ADC.
MAX_DIVINT  = 47_999    # Gives 1 kS/s
FAST_DIVINT = 191       # Gives 250 kS/s
# memory addresses
ADC_BASE = 0x400A0000   # See DATASHEET, p. 32
DREQ_ADC = 48           # See MAP
CS, RES, FCS, FIFO, DIV = ADC_BASE, ADC_BASE+0x04, ADC_BASE+0x08, ADC_BASE+0x0C, ADC_BASE+0x10
# bits
START_ONCE  = 1 << 2    # CS
START_MANY  = 1 << 3
ADC_READY   = 1 << 8
CS_ERR      = 1 << 9
CS_ERR_STICKY   = 1 << 10
FIFO_EN         = 1     # FCS
FCS_ERR_EN      = 1 << 2
DREQ_EN         = 1 << 3
FIFO_EMPTY      = 1 << 8
FCS_UNDER       = 1 << 10
FCS_UNDER_CLR   = 1 << 10
FCS_OVER        = 1 << 11
FCS_OVER_CLR    = 1 << 11
THRESH_1        = 1 << 24
FIFO_ERR    = 1 << 15   # FIFO

# config
BUF_BITSIZE_DEF = int(math.log2(link.txbuf_size)) + 1
BUF_SIZE_DEF = 2**BUF_BITSIZE_DEF   # 2*(link.TXBUF_SIZE - HDR_LEN); VERIFY!

# architecture
WORD_SIZE   = 2
FCLK        = 48_000_000    # cycle/sec; nominal clock frequency of the pico 2.

# Integrity & security
MAGIC           = 0xA55A
FRAME_LEN       = link.txbuf_size
HDR_LEN         = 12
PAYLOAD_BITLEN  = int(math.log2(FRAME_LEN))
PAYLOAD_LEN     = 1 << PAYLOAD_BITLEN
if FRAME_LEN - HDR_LEN > PAYLOAD_LEN:
    raise ValueError(
        "Misconfigured constants:\n"
        f"FRAME_LEN     = {FRAME_LEN}\n"
        f"HDR_LEN       = {HDR_LEN}\n"
        f"PAYLOAD_LEN   = {PAYLOAD_LEN}\n"
        )

# --- Globals ------------------------------------------------------------------
_converted = 0

# --- Functions ----------------------------------------------------------------
def get_cs_channel():
    return (mcn.mem32[CS] << 12) & 0xFFFFFFFF   # channel is 4 bytes.

def drain_fifo():
    while not mcn.mem32[FCS] & FIFO_EMPTY:
        mcn.mem32[FIFO]     # reading is popping.
    
def adc_initialization(ch:int=0, div_int:int=0) -> None:
    """Set the ADC control bits to operational values.
    """
    if 0 < div_int < 96:
        print("div_int 1..95 has no effect; use 0 or >=96\n")
    # Config:
    mcn.ADC(mcn.Pin(26 + ch))                   # Pick pin (channel)
    mcn.mem32[CS]  = 1 | ch << 12  
    while not mcn.mem32[CS] & ADC_READY: pass   # READY
    mcn.mem32[DIV] = div_int << 8               # Sampling rate as fraction of max rate
    mcn.mem32[FCS] = FIFO_EN | DREQ_EN | THRESH_1 | FCS_ERR_EN   # FIFO EN, DREQ EN, THRESH=1, track errors
    drain_fifo()

def dma_initialize(buf_bits=BUF_BITSIZE_DEF, seg_bits=0, trigger=False):
    """Set a DMA channel between the FIFO address and the buffer address.
    """
    if buf_bits < seg_bits:
        raise ValueError(f"buf_bits < seg_bits:\t{buf_bits} < {seg_bits}")

    # buffer alignment: 
    # (See ring_size, under DMA.pack_ctrl, in the MicroPython Documentation p. 267.)
    buf_size = 1 << buf_bits     # in bytes
        # buf_size = 2^(buf_bitsize-1), because it counts word depth, which is
        # half the byte depth.
    _raw = bytearray(2*buf_size)
    _off = (-uctypes.addressof(_raw)) % buf_size
    buf = memoryview(_raw)[_off:_off + buf_size]
        # The buffer is aligned - buf_bitsize smallest bits are 0.

    # dma configuration:
    buf_wordsize = buf_size // WORD_SIZE
    segments = 1 << seg_bits
    dma = rp2.DMA()
    dma.config(read=FIFO, write=buf,
                count=MODE_TRIGGER_SELF | (buf_wordsize//segments), 
                    # once a read is over, a new read attempt begins
                    # automatically.
                trigger=trigger,
                ctrl=dma.pack_ctrl(
                    size=1,             # Write one word (2 bytes) per burst.
                    inc_read=False,     # Don't increment read address.
                    inc_write=True,     # Do increment write address.
                    ring_sel=True,      # wrap available write addresses.
                    ring_size=buf_bits,
                    irq_quiet=0,        # Report each time 
                    treq_sel=DREQ_ADC))
    return dma, buf, uctypes.addressof(buf)

def _cleanup(dma:rp2.DMA, ch:int=0) -> None:

    # Shut dma down:
    if dma.active(): dma.active(False)

    # Clean registers:
    fcs = mcn.mem32[FCS]                        # read BEFORE disabling
    cs  = mcn.mem32[CS]
    if fcs & FCS_UNDER_CLR:
        print("FCS.UNDER - read from empty FIFO")
    if cs & CS_ERR_STICKY:
        print("CS.ERR_STICKY - at least one bad conversion")
    mcn.mem32[FCS]  = FCS_OVER_CLR | FCS_UNDER_CLR      # Clear flags; EN=0 disables FIFO
    mcn.mem32[CS]   = 1 | ch << 12 | CS_ERR_STICKY

    # Close dma:
    dma.close()

    return


def _quiesce(dma:rp2.DMA) -> None:
    """Halt the DMA and the ADC, and empty the FIFO, without closing the channel.
    """
    """Abort the DMA and the ADC, and empty the FIFO, without closing the channel."""
    # Clean 
    mcn.mem32[CS] &= ~START_MANY
    dma.active(False)
    drain_fifo()
    mcn.mem32[FCS] = FIFO_EN | DREQ_EN | THRESH_1 | FCS_OVER_CLR | FCS_UNDER_CLR | FCS_ERR_EN

    return


def dma_timing(ch:int=0, div_int=0):
    adc_initialization(ch=ch, div_int=div_int)
    dma, _, _ = dma_initialize(trigger=True)
    mcn.mem32[CS] |= START_MANY
    timeout_us = 1_000_000      # 1s timeout
    t0 = time.ticks_us()
    over = False
    while dma.active() and time.ticks_diff(time.ticks_us(), t0) < timeout_us:
        if mcn.mem32[FCS] & FCS_OVER_CLR:
            over = True
    if dma.active():
        _cleanup(dma, ch)
        return None
    if over:
        print("FCS.OVER - FIFO overflowed; DMA fell behind, samples LOST.\n")
        _cleanup(dma, ch)
        return None
    fs = BUF_SIZE_DEF / (time.ticks_diff(time.ticks_us(), t0) * 1e-6)
    print("fs = ", fs)
    _cleanup(dma, ch)
    gc.collect()
    return fs


def _on_segment(dma):
    global _converted
    _converted += 1

def _pack_u32_le(x:int):
    return bytes((
        
    ))

def ping_pong_loop(dma, buf, segments, op=None):  
    # type: (rp2.DMA, memoryview, int, Callable[[],float]|None) -> None
    """
    op (function): returns a timestamp, to be written into the frame.

    Integrity scheme:
        0  2  MAGIC   0xA55A, little-endian
        2  2  SEQ     consumed & 0xFFFF, little-endian
        4  4  CRC32   binascii.crc32(payload), little-endian
        8  4    TIME    ticks_diff(now, t0) ms, little-endian
        12 N    payload N = seg_size

    ---
    Emits one frame per completed segment. No catch-up: exactly one segment is
    consumed per iteration, so once (_converted - consumed) reaches 1 it never
    returns to 0. `segments` is a jitter-tolerance budget, not a performance knob.

    Per-segment time budget must cover: payload memcpy, CRC (~18 us/64 B, 
    ~2.3 ms at 8 kB), op(), and the frame write. A single pause is a constraint.

    The dominant pause is garbage collection, ~2.2-2.5 ms on device, during 
    which hard IRQs keep firing and the DMA keeps converting -- so an automatic 
    collection laps the ring while the main loop is frozen. Hence the scheduled 
    gc.collect() immediately after `consumed += 1`, where slack is maximal.

    Loop is optimized for minimal lags: no slicing, no prints.
    """
    global _converted

    usb_data = link.setup()     
    seg_size = len(buf) // segments   # in bytes
    seg_wordsize = seg_size // WORD_SIZE
    if seg_size != PAYLOAD_LEN:
        raise ValueError(f"seg_size {seg_size} != PAYLOAD_LEN {PAYLOAD_LEN}")
    _segs = [buf[k*seg_size:(k+1)*seg_size] for k in range(segments)]

    # Integrity
    _frame      = bytearray(FRAME_LEN)
    _frame[0]   = MAGIC & 0xFF
    _frame[1]   = (MAGIC >> 8) & 0xFF
    _frame_mv   = memoryview(_frame)
    _frame_pl   = _frame_mv[HDR_LEN:]

    # Initialization
    _converted   = 0   # No. of segments written to ring buffer.
    consumed    = 0    # No. of segments written to host.
    seg_no  = 0      # Current segment to read.
    dma.write   = uctypes.addressof(buf)
    dma.count   = MODE_TRIGGER_SELF | seg_wordsize
    _t0 = time.ticks_ms()
    try:
        # End of transfer flag
        dma.irq(handler=_on_segment, hard=True)
        # Clean state
        _quiesce(dma)
        # Send "on" message to the host:
        
        # Activate ADC w/r:
        dma.active(True)
        mcn.mem32[CS] |= START_MANY
        # Enter loop:
        while True:
            # Last written segment already read to host:
            if _converted == consumed:
                continue
            
            # print("dma.write:\t", dma.write)  # use to inspect drifts

            if mcn.mem32[CS] & CS_ERR_STICKY:
                raise RuntimeError("Some past ADC conversion encountered an error. Aborting.")
            if mcn.mem32[FCS] & FCS_OVER:
                raise RuntimeError("The FIFO has been overflowed. Aborting.")
            if mcn.mem32[FCS] & FCS_UNDER:
                raise RuntimeError("The FIFO has been underflowed. Aborting.")    
                    
            # Too many segments were written without read to host:
            if _converted - consumed >= segments:
                raise RuntimeError(f"DMA lapped host by {_converted - consumed} segments")
                
            # Transfer segment:
            _frame_pl[:] = _segs[seg_no]
            c = binascii.crc32(_frame_pl)
            if op is None:
                t_op = time.ticks_ms()
            else:
                t_op = op()

            t = time.ticks_diff(t_op, _t0)
            _frame[2]   = consumed & 0xFF
            _frame[3]   = (consumed >> 8) & 0xFF
            _frame[4]   = c & 0xFF
            _frame[5]   = (c >> 8) & 0xFF
            _frame[6]   = (c >> 16) & 0xFF
            _frame[7]   = (c >> 24) & 0xFF
            _frame[8]   = t & 0xFF
            _frame[9]   = (t >> 8) & 0xFF
            _frame[10]  = (t >> 16) & 0xFF
            _frame[11]  = (t >> 24) & 0xFF

            off = usb_data.write(_frame_mv)
            while off < FRAME_LEN:
                off += usb_data.write(_frame_mv[off:])
            
            # Update read count:
            consumed += 1
            # Update segment no.:
            seg_no = (seg_no + 1) % segments

            if consumed & 0xf == 0:
                gc.collect()

    except KeyboardInterrupt:   # User interrupt is considered benign.
        pass
    finally:                    # Shut down processes and prepare for reactivation.
        dma.irq(handler=None)
        _quiesce(dma)
    