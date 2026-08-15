"""Frame layout, framing primitives, and the streaming parser.

Must correspond exactly to the frame written by adc.ping_pong_loop.

Header:
        0  2    MAGIC   0xA55A, little-endian
        2  2    SEQ     consumed & 0xFFFF, little-endian
        4  4    CRC32   binascii.crc32(payload), little-endian
        8  4    TIME    ticks_diff(now, t0) ms, little-endian
Payload:
        12 N    payload N = seg_size
"""
from io import SEEK_END
import math
from typing import BinaryIO
import zlib

from aquarium.pico2w.link_consts import TXBUF_DEFAULT
from aquarium.pico2w.adc_consts import HDR_LEN

# --- Constants ----------------------------------------------------------------
# Offsets and sizes
MAGIC_LE        = b'\x5a\xa5'       # 0xA55A little-endian. Compare to adc.py
MAGIC_SIZE      = 2
SEQ_SIZE        = 2
CRC32_SIZE      = 4
OFF_CRC   = MAGIC_SIZE + SEQ_SIZE       # 4
OFF_TIME  = OFF_CRC + CRC32_SIZE        # 8
FRAME_SIZE      = TXBUF_DEFAULT
PAYLOAD_BLEN  = int(math.log2(FRAME_SIZE))
PAYLOAD_SIZE     = 1 << PAYLOAD_BLEN
if FRAME_SIZE < PAYLOAD_SIZE + HDR_LEN:
    raise ValueError(
        "Misconfigured constants:\n"
        f"FRAME_LEN     = {FRAME_SIZE}\n"
        f"HDR_LEN       = {HDR_LEN}\n"
        f"PAYLOAD_LEN   = {PAYLOAD_SIZE}\n"
        )

# --- Functions ----------------------------------------------------------------
def _find_phase(buf, frame_size, p=0):
    """Offset of the first two-frame-confirmed MAGIC, or None."""
    while True:
        p = buf.find(MAGIC_LE, p)
        if p < 0 or p + frame_size + MAGIC_SIZE > len(buf):
            return None
        if buf[p+frame_size:p+frame_size+MAGIC_SIZE] == MAGIC_LE:
            return p
        p += 1

def _find_phase_f(f:BinaryIO, frame_size, span=None):
    """Locate the first two-frame-confirmed MAGIC. Returns its file offset, or None."""
    f.seek(0)
    buf = f.read(span if span is not None else 4*frame_size)
    return _find_phase(buf, frame_size)

def _last_aligned(f:BinaryIO, frame_size, phase):
    """Seek to the newest frame-aligned pair and return it, or None."""
    end = f.seek(0, SEEK_END)
    if end - phase < 2*frame_size:
        return None
    pos = phase + (end - phase - 2*frame_size) // frame_size * frame_size
    f.seek(pos)
    chunk = f.read(2*frame_size)
    return chunk

def get_magic(frame):
    return (frame[0] | (frame[1] << 8))
    
def get_seq(frame):
    return (frame[2] | (frame[3] << 8))

def get_time(frame):
    return (frame[8] | (frame[9] << 8) | (frame[10] << 16) | (frame[11] << 24))

def check(chunk, frame_size):
    """Verify a frame pair. Returns None if clean, else a fault string."""
    if chunk[0:2] != MAGIC_LE:
        return "alignment lost"
    if chunk[frame_size:frame_size+2] != MAGIC_LE:
        return "alignment lost (second frame)"
    seq = chunk[2] | (chunk[3] << 8)
    seq2 = chunk[frame_size+2] | (chunk[frame_size+3] << 8)
    if (seq + 1) & 0xFFFF != seq2:
        return "seq gap: %d -> %d" % (seq, seq2)
    for base in (0, frame_size):
        i = MAGIC_SIZE+SEQ_SIZE
        j = i + CRC32_SIZE
        want = int.from_bytes(chunk[base+i:base+j], 'little')
        got = zlib.crc32(chunk[base+HDR_LEN:base+frame_size])
        if want != got:
            return "crc mismatch at frame seq %d" % (chunk[base+2] | chunk[base+3] << 8)
    return None

def _locked(buf:bytearray, i, frame):
    """MAGIC at i, confirmed by MAGIC at i+frame."""
    if len(buf) < 2*frame:
        return False
    return (buf[i:i+2] == MAGIC_LE) and (buf[i+frame:i+frame+2] == MAGIC_LE)

def parse(buf:bytearray, frame_size: int):
    """Parse raw data bytes."""
    i = MAGIC_SIZE
    j = i + SEQ_SIZE
    k = j + CRC32_SIZE
    while True:
        phase = _find_phase(buf, frame_size)
        if phase is None:
            del buf[:max(0, len(buf) - (frame_size + 1))]
            return
        del buf[:phase]
        while _locked(buf, 0, frame_size):
            yield (
                int.from_bytes(buf[i:j], 'little'),
                int.from_bytes(buf[k:HDR_LEN], 'little'),
                bytes(buf[HDR_LEN:frame_size]))
            del buf[:frame_size]
