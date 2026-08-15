"""Offline reading and plotting of a completed Listener output file.

Single-pass bulk path. `frames.parse` stays the streaming path, for consumers
that need frames as they arrive.
"""
import zlib

from os.path import join as join_paths

import numpy as np
import matplotlib.pyplot as plt

from aquarium.pico2w.adc_consts import FAST_DIVINT, WORD_SIZE
from aquarium.pico2w.adc_props import ERR_BIT, CODE_MASK, dtoa, sample_period_s
from .frames import (
    FRAME_SIZE, HDR_LEN, MAGIC_LE, MAGIC_SIZE, OFF_CRC, OFF_TIME,
    _find_phase, get_seq,
)

# --- Constants ----------------------------------------------------------------
DATA_DIR = 'data'

# --- Functions ----------------------------------------------------------------
def load(path,
    divint=FAST_DIVINT,
    frame_size=FRAME_SIZE,
    check_crc=True
    ):
    """Single-pass offline read of a Listener output file.
 
    Tolerates the marker prefix, a truncated final frame, and SEQ gaps.
    Sample times are reconstructed from divint and unwrapped SEQ, not from the
    frame TIME field, which dates staging rather than conversion.
 
    CRC failures are recorded, not dropped: framing already catches loss and
    insertion. Per-sample value integrity is therefore not kept.

    Returns a dict:
        words   uint16 raw FIFO words, concatenated
        volts   float64 volts, same length
        err     bool mask, per-conversion error flag
        t       float64 seconds from the first retained sample
        seq     int   per-frame SEQ as transmitted (wrapped)
        idx     int   per-frame unwrapped position, in frames
        time_ms int   per-frame TIME field
        gaps    list of ("seq", prev, next) or ("resync", from_off, to_off)
        bad_crc list of SEQ values whose payload CRC failed
        n_err   int   count of error-flagged conversions
    """
    with open(join_paths(DATA_DIR, path), 'rb') as f:
        raw = f.read()

    # Setup
    mv = memoryview(raw)    # raw[i:j] creates a new copy, mv[i:j] is in place.
    n = len(raw)
 
    p = _find_phase(raw, frame_size)
    if p is None:
        raise ValueError(f"{path}: no two-frame-confirmed MAGIC")
 
    nsamp = (frame_size - HDR_LEN) // WORD_SIZE # number of samples ("words") per frame
    nmax = (n - p) // frame_size            # exact upper bound on whole frames

    block = np.empty((nmax, nsamp), dtype='<u2')
    seq_a = np.empty(nmax, dtype=np.int32)
    idx_a = np.empty(nmax, dtype=np.int64)
    tms_a = np.empty(nmax, dtype=np.int64)

    gaps, bad_crc = [], []
    prev_seq = None
    pos = 0                 # unwrapped frame index
    k = 0                   # frames retained

    while p + frame_size <= n:
        # Validation
        if raw[p:p + MAGIC_SIZE] != MAGIC_LE:
            j = _find_phase(raw, frame_size, p)
            if j is None:
                break
            gaps.append(("resync", p, j))
            p = j
            continue
 
        seq = get_seq(mv[p:])
        if prev_seq is not None:
            d = (seq - prev_seq) & 0xFFFF
            if d != 1:
                gaps.append(("seq", prev_seq, seq))
            pos += d
        prev_seq = seq

        if check_crc:
            want = int.from_bytes(raw[p + OFF_CRC:p + OFF_TIME], 'little')
            got = zlib.crc32(mv[p + HDR_LEN:p + frame_size])
            if want != got:
                bad_crc.append(seq)

        # Extraction
        seq_a[k] = seq
        idx_a[k] = pos
        tms_a[k] = int.from_bytes(raw[p + OFF_TIME:p + HDR_LEN], 'little')
        block[k] = np.frombuffer(raw,
            dtype='<u2',        # interpret as little-endian, unsigned 16 bit (2 byte) integers
            offset=p + HDR_LEN, # Begin from
            count=nsamp         # How many
            )
        k += 1
        p += frame_size

    # Collection
    if k == 0:
        raise ValueError(f"{path}: MAGIC found but no whole frame follows it")

    idx = idx_a[:k]
    words = block[:k].reshape(-1)           # flatten; view, not a copy
    dt = sample_period_s(divint)
    t = (np.repeat(idx * nsamp, repeats=nsamp)
         + np.tile(np.arange(nsamp, dtype=np.int64), k)) * dt
        # convert idx to full time array.

    err = (words & ERR_BIT) != 0
    return {
        "words":   words,
        "volts":   dtoa(words),
        "err":     err,
        "t":       t,
        "seq":     seq_a[:k],
        "idx":     idx,
        "time_ms": tms_a[:k],
        "gaps":    gaps,
        "bad_crc": bad_crc,
        "n_err":   int(err.sum()),
        "dt":      dt,
    }


def plot_run(path, divint=FAST_DIVINT, stride=1,
         mark_err=True, ax=None, save=None, show=True):
    """Plot a capture as volts against seconds.
 
    stride decimates by simple subsampling.
    """
    d = load(path, divint=divint)
    t, v = d["t"][::stride], d["volts"][::stride]
 
    if ax is None:
        _, ax = plt.subplots(figsize=(12, 4))
    fig = ax.get_figure(root=True)
    assert fig is not None
    
    ax.plot(t, v, lw=0.4)
 
    if mark_err and d["n_err"]:
        e = d["err"][::stride]
        ax.plot(t[e], v[e], 'r.', ms=2, label=f"conv error ({d['n_err']})")
        ax.legend(loc="upper right")
 
    rate = 1.0 / d["dt"]
    ax.set_xlabel("t [s]")
    ax.set_ylabel("V")
    ax.set_title(
        f"{path}  |  {len(d['seq'])} frames, {len(v) * stride} samples  |  "
        f"{rate / 1e3:.1f} kS/s (divint={divint})  |  "
        f"gaps={len(d['gaps'])} crc_fail={len(d['bad_crc'])}")
    ax.grid(alpha=0.3)
 
    if save:
        fig.savefig(save, dpi=150, bbox_inches="tight")
    if show:
        plt.show()
    return d

def frame_means(path,
    divint=FAST_DIVINT,
    frame_size=FRAME_SIZE,
    check_crc=False,
    out=None
    ):
    """Per-frame mean of masked codes over a completed capture.

    Codes are masked with CODE_MASK before averaging: bit 15 is the
    per-conversion error flag, not signal.

    Setting out=False suppresses file output.
    
    Writes "seq,mean" rows to `out`, default {path}_mean.out; pass out=False to
    skip the file. Returns a dict:
        seq     int     per-frame SEQ as transmitted (wrapped)
        idx     int     per-frame unwrapped position, in frames
        mean    float64 per-frame mean code
        t       float64 conversion time of each frame's first sample
        d       the underlying load() dict
    """
    d = load(path, divint=divint, frame_size=frame_size, check_crc=check_crc)
    nsamp = (frame_size - HDR_LEN) // WORD_SIZE
    m = (d["words"] & CODE_MASK).reshape(-1, nsamp).mean(axis=1)
    t = d["idx"] * nsamp * d["dt"]

    if out is not False:
        out = join_paths(DATA_DIR, out if out else f"{path}_mean.out")
        with open(out, 'w') as g:
            g.write("seq,mean\n")
            for s, v in zip(d["seq"], m):
                g.write(f"{s},{v:.3f}\n")

    return {"seq": d["seq"], "idx": d["idx"], "mean": m, "t": t, "d": d}