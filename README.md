# Project Aquarium

Purpose:
Measure interaction between surfactants and capillary waves (ripples)

Structure:
- archive/      Junk that I don't have the heart to delete
- code/         Simulations, analysis
- data_raw/     Raw measurements
- data_proc/    Processed data
- design/       CAD, diagrams
- docs/         Theory
- images/       Photos of setup
- notes/         lab notes
- reports       Presentations, sum-ups, 
- results/      Figures, tables


# Transfer rate — summary

Sample data moves ADC FIFO → DMA → ring buffer → staged frame → CDC TX ring → USB →
host tty → file. Two things bind the achievable sample rate: USB transport, and the
CPU time available per segment.

**Transport.** Measured device-side, host-confirmed:

| txbuf = write length | rate |
|---|---|
| 1036 | ~508 kB/s |
| 2060 | ~638 kB/s |
| 4108 | ~733 kB/s |
| 8204 | ~795 kB/s |

Full-speed USB bulk caps at 19 × 64 B per 1 ms frame = 1.216 MB/s, so 8204 sits at 65%
of the bus. In sample terms the streaming ceiling is ~795 kB/s ÷ 2 B ≈ 400 kS/s,
against the ADC's own 500 kS/s — transport binds first.

Rate scales with frame size because the 12-byte header and the per-frame Python cost
amortise over more payload, not because the bus gets faster. Two rules follow:

- **Each `write` call's length must equal `txbuf` exactly.** `txbuf+8` costs ~30%;
  `txbuf−8` collapses to ~119 kB/s. Empirical, no mechanism established.
- **txbuf must be `2^k + 12`** — 1036, 2060, 4108, 8204. Other values fail a
  fixed-length slice assignment at runtime.

**CPU budget.** The loop must emit one frame per segment interval
(`seg_samples × max(96, div_int+1) / 48e6`). Required transport is
`FRAME_LEN / segment_interval`. Also in that interval: a payload-sized memcpy, the
CRC (~18 µs per 64 B, so ~2.3 ms at 8 kB), and the `op()` call.

**The real constraint is jitter, not the mean.** The loop consumes exactly one segment
per iteration and has no catch-up: once `_converted - consumed` reaches 1 it never
returns to 0. A single pause is permanent damage, and `segments` sets only how many
such pauses the run survives.

The dominant pause is garbage collection — ~2.3 ms measured on device, during which
hard IRQs keep firing and the DMA keeps converting. Automatic collection lands at an
arbitrary phase and laps the ring. Mitigations, both required:

- Call `gc.collect()` on a schedule at the point of maximum slack (right after
  `consumed += 1`), every N frames, N large enough that the runtime never collects
  first (~215 B/frame allocation, ~410 kB free → N=256 leaves ~7× margin).
- Widen the ring: `seg_blen ≥ 2`. Note `ring_size` is a 4-bit DMA field, so
  `buf_bits ≤ 15` and therefore `seg_blen ≤ 15 − PAYLOAD_BLEN`. At txbuf 8204 that
  caps `seg_blen` at 2.

Raising txbuf buys transport headroom and spends segment tolerance, one bit for one.

**Current operating point:** txbuf 8204, `div_int=191` (500 kB/s), `seg_blen=2`, runs
with headroom. This is the maximum rate that divides nicely, since the PWM and the sampler seemingly use the same clock (ticking at 48MHz), and txbuf 8204 cannot sustain the 1MB/s required by `div_int<=95`.

**Sanity check for any timing measurement:** a frame time implying more than
1.216 MB/s means the assumed `txbuf` or `seg_size` is wrong.
