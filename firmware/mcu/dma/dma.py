import uctypes

import rp2

from . import config as cfg

def initialize(
        read, buf_bits=cfg.BUF_BITSIZE_DEF, seg_bits=0, trigger=False, treq=None
        ):
    """Set a DMA channel.

    treq (address): transfer request.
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
    buf_wordsize = buf_size // cfg.WORD_SIZE
    segments = 1 << seg_bits
    dma = rp2.DMA()
    dma.config(read=read, write=buf,
                count=cfg.MODE_TRIGGER_SELF | (buf_wordsize//segments), 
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
                    treq_sel=treq))
    return dma, buf, uctypes.addressof(buf)