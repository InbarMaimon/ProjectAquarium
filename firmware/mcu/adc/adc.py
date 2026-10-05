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

import time
import gc

import uctypes
import binascii
import machine as mcn
import rp2

from . import config as cfg
from comm.link import setup as link_setup
from dma import dma
from dma.config import BUF_SIZE_DEF, DREQ_ADC

# --- Constants ----------------------------------------------------------------

# --- Globals ------------------------------------------------------------------
_converted = 0

# --- Functions ----------------------------------------------------------------
def get_cs_channel():
    return (mcn.mem32[cfg.CS] << 12) & 0xFFFFFFFF   # channel is 4 bytes.

def drain_fifo():
    while not mcn.mem32[cfg.FCS] & cfg.FIFO_EMPTY:
        mcn.mem32[cfg.FIFO]     # reading is popping.
    
def adc_initialization(ch:int=0, div_int:int=0) -> None:
    """Set the ADC control bits to operational values.
    """
    if 0 < div_int < 96:
        print("div_int 1..95 has no effect; use 0 or >=96\n")
    # Config:
    mcn.ADC(mcn.Pin(26 + ch))                   # Pick pin (channel)
    mcn.mem32[cfg.CS]  = 1 | ch << 12  
    while not mcn.mem32[cfg.CS] & cfg.ADC_READY: pass   # READY
    mcn.mem32[cfg.DIV] = div_int << 8               # Sampling rate as fraction of max rate
    mcn.mem32[cfg.FCS] = cfg.FIFO_EN | cfg.DREQ_EN | cfg.THRESH_1 | cfg.FCS_ERR_EN   # FIFO EN, DREQ EN, THRESH=1, track errors
    drain_fifo()


def _cleanup(dma:rp2.DMA, ch:int=0) -> None:

    # Shut dma down:
    if dma.active(): dma.active(False)

    # Clean registers:
    fcs = mcn.mem32[cfg.FCS]                        # read BEFORE disabling
    cs  = mcn.mem32[cfg.CS]
    if fcs & cfg.FCS_UNDER_CLR:
        print("FCS.UNDER - read from empty FIFO")
    if cs & cfg.CS_ERR_STICKY:
        print("CS.ERR_STICKY - at least one bad conversion")
    mcn.mem32[cfg.FCS]  = cfg.FCS_OVER_CLR | cfg.FCS_UNDER_CLR      # Clear flags; EN=0 disables FIFO
    mcn.mem32[cfg.CS]   = 1 | ch << 12 | cfg.CS_ERR_STICKY

    # Close dma:
    dma.close()

    return


def _quiesce(dma:rp2.DMA) -> None:
    """Halt the DMA and the ADC, and empty the FIFO, without closing the channel.
    """
    """Abort the DMA and the ADC, and empty the FIFO, without closing the channel."""
    # Clean 
    mcn.mem32[cfg.CS] &= ~cfg.START_MANY
    dma.active(False)
    drain_fifo()
    mcn.mem32[cfg.FCS] = (
        cfg.FIFO_EN 
        | cfg.DREQ_EN 
        | cfg.THRESH_1 
        | cfg.FCS_OVER_CLR
        | cfg.FCS_UNDER_CLR 
        | cfg.FCS_ERR_EN
        )

    return


def dma_timing(ch:int=0, div_int=0):
    adc_initialization(ch=ch, div_int=div_int)
    dma_ob, _, _ = dma.initialize(
        read=cfg.FIFO, trigger=True, treq=DREQ_ADC
    )
    mcn.mem32[cfg.CS] |= cfg.START_MANY
    timeout_us = 1_000_000      # 1s timeout
    t0 = time.ticks_us()
    over = False
    while dma_ob.active() and time.ticks_diff(time.ticks_us(), t0) < timeout_us:
        if mcn.mem32[cfg.FCS] & cfg.FCS_OVER_CLR:
            over = True
    if dma_ob.active():
        _cleanup(dma_ob, ch)
        return None
    if over:
        print("FCS.OVER - FIFO overflowed; DMA fell behind, samples LOST.\n")
        _cleanup(dma_ob, ch)
        return None
    fs = BUF_SIZE_DEF / (time.ticks_diff(time.ticks_us(), t0) * 1e-6)
    print("fs = ", fs)
    _cleanup(dma_ob, ch)
    gc.collect()
    return fs


def _on_segment(dma:rp2.DMA):
    global _converted
    _converted += 1

def _pack_u32_le(x:int):
    return bytes((
        
    ))

def ping_pong_loop(dma:rp2.DMA, buf:memoryview, segments:int, op=None) -> None:  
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

    usb_data = link_setup()
    seg_size = len(buf) // segments   # in bytes
    seg_wordsize = seg_size // cfg.WORD_SIZE
    if seg_size != cfg.PAYLOAD_LEN:
        raise ValueError(f"seg_size {seg_size} != PAYLOAD_LEN {cfg.PAYLOAD_LEN}")
    _segs = [buf[k*seg_size:(k+1)*seg_size] for k in range(segments)]

    # Integrity
    _frame      = bytearray(cfg.FRAME_LEN)
    _frame[0]   = cfg.MAGIC & 0xFF
    _frame[1]   = (cfg.MAGIC >> 8) & 0xFF
    _frame_mv   = memoryview(_frame)
    _frame_pl   = _frame_mv[cfg.HDR_LEN:]

    # Initialization
    _converted   = 0   # No. of segments written to ring buffer.
    consumed    = 0    # No. of segments written to host.
    seg_no  = 0      # Current segment to read.
    dma.write   = uctypes.addressof(buf)
    dma.count   = cfg.MODE_TRIGGER_SELF | seg_wordsize
    _t0 = time.ticks_ms()
    try:
        # End of transfer flag
        dma.irq(handler=_on_segment, hard=True)
        # Clean state
        _quiesce(dma)
        # Send "on" message to the host:
        
        # Activate ADC w/r:
        dma.active(True)
        mcn.mem32[cfg.CS] |= cfg.START_MANY
        # Enter loop:
        while True:
            # Last written segment already read to host:
            if _converted == consumed:
                continue
            
            # print("dma.write:\t", dma.write)  # use to inspect drifts

            if mcn.mem32[cfg.CS] & cfg.CS_ERR_STICKY:
                raise RuntimeError("Some past ADC conversion encountered an error. Aborting.")
            if mcn.mem32[cfg.FCS] & cfg.FCS_OVER:
                raise RuntimeError("The FIFO has been overflowed. Aborting.")
            if mcn.mem32[cfg.FCS] & cfg.FCS_UNDER:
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
            while off < cfg.FRAME_LEN:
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
    