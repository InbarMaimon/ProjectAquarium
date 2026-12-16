# VCM stiction rig — handoff: host restructured, detector built; next: RC filter, calibration, threshold

Board: **RP2350** (Pico 2 W). MicroPython device + Linux host over USB CDC, two
interfaces: REPL (diagnostics) and a data interface carrying the sample stream.

Goal: drive the coil through a duty ramp while streaming ADC samples to a host
file; detect breakout in near-real-time and stop the run. Many segments per
session, recording initial duty, breakout duty, and weight height per segment.

**Status change since last session.** The host side is now objects in a package,
not one flat module: `Worker`/`Listener`/`Keeper`/`Observer`, with `dry_run1`
rewritten onto them and reporting a `cause` for every run. The breakout detector
exists and is untuned. Two signal-chain findings landed: the plotted time axis
was silently wrong (§5.1), and the large oscillations seen in earlier means
traces are a **sampling artefact of PWM-commensurate rates**, not mechanics
(§5.2). `dtoa`'s scale is probably wrong by exactly 16 (§5.3). The RC filter is
still unbuilt and is now unambiguously the top blocker.

---

## 1. Layout

Host, two packages. See `DEPENDENCIES.md` for the full edge table.

```
aquarium/pico2w/        board-facing, shared across products
  adc_consts.py  link_consts.py     mirrors of firmware constants
  adc_props.py                      dtoa, sample_period_s, code-space constants
  serial_repl.py  vsp.py            ports, paste-mode transfer, VSP discovery
products/GVCM_051_025_01/tests/     this experiment
  frames.py       wire format, framing primitives, streaming parse
  workers.py      Worker base, Listener
  keeper.py       Keeper, DeviceError
  observers.py    observe (faults), Observer (breakout detector)
  inspection.py   load, plot, frame_means
  scheduler.py    dry_run1, main
```

Firmware is a disjoint tree (`adc.py`, `link.py`, `motor.py`, `motor_tests.py`,
`motor_interface.py`, `boot.py`, `main.py`, `cdc_tests.py`, `txbuf.cfg`). No
import edge crosses in either direction: `link.py` needs `usb.device`, absent on
the host; everything host-side needs numpy, absent on the device. Shared
constants are **duplicated by hand** into `adc_consts.py` / `link_consts.py`.
`serial_repl.py` exists in both trees and they are different modules.

Subproject imports are explicit-relative (`from .frames import ...`), so run
modules as `python -m products.GVCM_051_025_01.tests.scheduler`; a notebook has
no package context and must use the full dotted path or a `sys.path` entry.

---

## 2. Device — settled facts

### 2.1 Acquisition

- ADC FIFO → DMA (DREQ-paced, `treq_sel=DREQ_ADC`) → ring buffer, wrapped via
  `ring_sel`/`ring_size`.
- RP2350 `TRANS_COUNT` top nibble = MODE. `MODE_TRIGGER_SELF = 0x1 << 28`
  written via `dma.count` (unmasked path; `pack_ctrl` has no MODE field). On
  sequence completion the channel reloads and restarts itself. Readback includes
  the MODE nibble — mask diagnostics with `COUNT_MASK = 0x0FFFFFFF`.
- `dma.active(0)` = `dma_channel_abort`: annuls the outstanding count without
  completing the sequence, preserves MODE.
- `_quiesce(dma)`: clears START_MANY, aborts DMA, drains FIFO, rewrites FCS
  (**including `FCS_ERR_EN`** — never drop it from that write). Caller
  reprograms `dma.write` and `dma.count` after.
- `ping_pong_loop`: hard-IRQ handler increments `_converted` per completed
  segment; main loop drains one segment per iteration; lap check
  `_converted - consumed >= segments` → `raise`. Fault checks read **FCS, never
  FIFO** (reading FIFO pops a sample). `finally: dma.irq(None); _quiesce(dma)`,
  and `finally` does **not** touch duty. Arm DMA before setting START_MANY
  (reverse order overflows the 4-entry FIFO).
- Exit tail: up to one segment discarded at shutdown. **Accepted loss**; `load`
  tolerates a truncated final frame.
- **No `print()` inside the frame loop.** Each REPL write is blocking and costs
  a large fraction of a segment interval.

**The loop has no catch-up mechanism.** Each iteration consumes exactly one
segment, so if `_converted - consumed` ever reaches 1 the gap never closes. A
single transient is permanent damage. `segments` is therefore a *tolerance*
budget, not a performance knob: each doubling roughly doubles time-to-failure
without stabilising a loop that is genuinely too slow. Distinguishing "too slow
on average" from "hit one transient" needs `_dt`, not the frames-to-failure count.

### 2.2 ADC numbers

- Silicon ceiling 48 MHz / 96 cycles = **500 kS/s**. Sample period is
  `max(96, div_int+1)/48e6` s; the 96-cycle floor dominates below `div_int=96`.
- `MAX_DIVINT = 47_999` → 1 kS/s. 1199 → 40 kS/s. 479 → 100 kS/s. 287 → 167 kS/s.
  191 → 250 kS/s.
- `FCS.ERR_EN` is set, so FIFO words carry the per-conversion error flag in
  bit 15 and payload words span 0x0000–0x8FFF. **Any code converting words to a
  physical quantity must mask `& 0x0FFF` first.**
- The 20 kHz PWM fundamental needs ≥40 kS/s for Nyquist. **The RC anti-alias
  filter is unbuilt; every capture at every rate aliases.**

### 2.3 GC — the solved lap mechanism

Automatic garbage collection freezes the interpreter ~2.3 ms (measured
2245–2517 µs) while the DMA keeps converting and **hard IRQs keep firing**, so
`_converted` advances while the loop is frozen. Ruled out first, each by
measurement: transport, heap exhaustion, phase drift, host backpressure, DMA
stall. Fix, both retained:

1. **Scheduled collection** immediately after `consumed += 1`, when a fresh
   segment has just started. Cost is dominated by heap scan regardless of N, so
   larger N is strictly cheaper: N=16 ≈ 5% of throughput, N=256 ≈ 0.3%. The
   constraint is only that `N × alloc_per_frame` stays well under free heap.
   Estimated ~215 B/frame → N=256 uses ~55 kB against ~410 kB free.
   **`adc.py` currently uses N=16** (`consumed & 0xf`); raising it to 0xFF is
   free throughput once `alloc_per_frame` is confirmed.
2. **Wider ring**: `seg_blen=2` (4 segments), so a pause is absorbed.

Allocation reduction moved the old failure point 5.0 s → 5.85 s at `divint=287`:
`_segs` hoisted out of the loop, and `usb_data.write(_frame_mv)` unsliced on the
first attempt. Use `consumed` at the raise as the metric, never a plot endpoint.

### 2.4 Transport

`CDCInterface` (micropython-lib `usb-device-cdc`), `timeout=0`:

- `write(buf)` is partial-capable here, so every emit must use the
  offset-advancing drain loop.
- `flush()` raises `OSError -110` under `timeout=0`. Never spin on
  `usb_data._wb.readable()` inside the loop.

Measured (device-side, host-confirmed, ≥10 runs/point): txbuf 1036 → ~508 kB/s,
2060 → ~638, 4108 → ~733, 8204 → ~795. **Each `write` call's length must equal
`txbuf` exactly**; `txbuf+8` degrades ~30%, `txbuf−8` collapses to ~119 kB/s.
Empirical, no mechanism story.

Full-speed USB bulk caps at 19 × 64 B per 1 ms frame = **1.216 MB/s**. Use it as
a sanity check: any timing implying more means the assumed `txbuf` or `seg_size`
is wrong. In sample terms the streaming ceiling is ~795 kB/s ÷ 2 B ≈ 400 kS/s,
below the ADC's 500 kS/s, so transport binds at high rates.

**txbuf must be `2^k + HDR_LEN`** — legal values 1036, 2060, 4108, 8204 — because
`PAYLOAD_LEN = 1 << int(log2(FRAME_LEN))` and `_frame_pl[:] = _segs[seg_no]` is a
fixed-length slice assignment. Current: **txbuf = 8204**, `PAYLOAD_LEN = 8192`.
Host changes it by writing `txbuf.cfg` over the REPL and hard-resetting;
`link_consts.TXBUF_DEFAULT` must be kept in step. `setup()` takes no `txbuf`
argument; `adc.py` reads `link.txbuf_size` at import, correct because `boot.py`
runs `setup()` first.

**`ring_size` is a 4-bit field: `buf_bits <= 15`.** With `PAYLOAD_BLEN = 13` at
txbuf 8204, the maximum is **`seg_blen = 2`** — 4 segments, 32 kB ring;
`seg_blen=3` raises `ValueError: bad field value`. So raising txbuf for
transport headroom *spends* segment tolerance one for one. Going beyond 32 kB
means abandoning `ring_sel` and wrapping manually — a different design.

**The REPL CDC has no Python-level handle.** `builtin_driver=True` resolves to
`BUILTIN_DEFAULT`, opaque; `_Device._itfs` is populated solely from the `*itfs`
passed to `config()`. Settled from source — do not go looking again. Device-side
REPL I/O is `sys.stdout`/`sys.stdin`.

### 2.5 Frame layout — committed

```
offset size field
0      2    MAGIC   0xA55A little-endian  (b'\x5a\xa5')
2      2    SEQ     consumed & 0xFFFF, little-endian
4      4    CRC32   binascii.crc32(payload), little-endian
8      4    TIME    ticks_diff(op(), _t0) ms, little-endian
12     N    payload N = seg_size = PAYLOAD_LEN
```

- Frames travel on the **data** interface only.
- MAGIC needs ≥1 of bits 14:12 set so no payload word can alias it; 0xA55A has
  bit 13. Byte-shifted aliasing is handled by two-frame confirmation.
- SEQ is masked at write time; a gap of exactly 2^16 segments is the only
  undetectable skip.
- **TIME dates staging, not conversion**, and carries the loop's jitter at 1 ms
  resolution. Never use it for the time axis; see §3.3.
- `binascii.crc32` is 18 µs / 64 B measured; extrapolated ~2.3 ms at 8 kB, i.e.
  ~14% of a segment interval — **still unmeasured at the current payload size**.
  Per-sample value integrity is a non-goal, so dropping the CRC is sanctioned if
  it proves to be a budget problem. CRC is computed over the staged copy, so a
  host-observed mismatch is unambiguously transport-side.

### 2.6 Motor and ramp

`Motor` owns pins and duty state, one instance per session; segment drivers
(`Ramp`, later sine) are affiliated with it. `op` is a zero-argument callable
**returning a `ticks_ms` value on every path**; the run ends only when the
scheduler sends `\x03`.

```
DEF_DUTY_PERCENT = 0   DUTY_CEILING = 12.0   DEF_PUSH = True
RAMP_STEP_PCT = 0.02   RAMP_PERIOD_MS = 50
Motor.__init__(duty, direction, ceiling, floor, freq)
Ramp.__init__(motor, step, period_ms)
```

- **`step` and `period_ms` are `Ramp` parameters, not `Motor` parameters.**
- Instance-owned pins: a second `Motor` double-claims GP0–GP2.
- `set_duty` writes the PWM unconditionally, not gated on `enabled` — harmless
  electrically (RESET low disables the driver), and it is what makes `enable()`
  correct without a staged-duty mechanism.
- `graceful_shutdown` costs `duty/ddu × dt` seconds — 1 s per 1% at the
  defaults, 8 s from 8%. It decrements `self.duty` itself so state and hardware
  stay in step.
- Wall-clock pacing: `__call__` gates on `ticks_diff(now, self._t)` and returns
  early (still returning `now`). Confirmed: the ramp reached exactly 8.00% in a
  25 s run at 0.4%/s independent of frame cadence. `self._t = now` on service
  (not `ticks_add`) means each step is late by up to one segment interval,
  cumulatively. Accepted.
- Stepping a disabled motor **raises**. `_duty_u16` clamps 0–100 and gives **no
  protection for the coil**; `Motor.ceiling` is the only real guard.
- Duty is in **percent** everywhere except the `_duty_u16` boundary.
- Device is single-threaded; the ramp is driven from inside `ping_pong_loop`.
- **Open, ~60%:** constructing `PWM(Pin(PIN_PWM))` may reset the slice, making
  live-duty readback impossible. Falsifier: with the weight held, read
  `pwm.duty_u16()`, construct a new `PWM` on the same pin, read again. Standing
  constraint either way: do not reconstruct `Motor` mid-session.

---

## 3. Host architecture

### 3.1 Four threads, four objects

1. **Keeper** (`Keeper`) — blocks in `sr.run(repl, loop_prompt)`. Sole *reader*
   of the REPL port. Owns the device error channel: a device-side traceback is
   not a host exception (the MCU prints it and returns to the prompt, so
   `sr.run` returns normally), hence `keeper.raised` = `b'Traceback' in out` and
   `Keeper.once` for synchronous setup blocks, which raises `DeviceError`.
2. **Listener** (`Listener`) — `read_to_file` on the data port. Sole *reader* of
   that port. `prime()` unlinks the output and flushes the port's input queue,
   dropping the `\xA5\xA5DATAPORT` marker that `find_data_port` left there;
   `close(drain_s)` sleeps, stops, joins, and closes the port **only if the
   reader actually ended**, else reports `"reader hung"`.
3. **Observer** (`Observer`) — breakout detector, §3.2. `observe` (fault
   sampler) still exists and is still not wired into a run.
4. **Scheduler** (`dry_run1`) — owns the run. Sends `\x03` via `sr.interrupt`,
   which is **write-only** and therefore safe from a non-reader thread; the
   naming is the guard. A lock was considered and rejected: the only lock that
   would matter is one held across the keeper's blocking read, which would
   deadlock the very `\x03` the design depends on.

`Worker` gives all three the same shape: one thread, one `stop` Event, and
`_guard` wrapping `_run` so a failure lands in `self.err` instead of vanishing.
`start()` twice raises. `join(timeout)` returns whether the thread ended — but
returns True for a never-started worker, which is a wart.

The scheduler cannot change duty mid-run (the device reads nothing but `\x03`
inside the loop), hence the ramp is device-side via `op`. Duty changes happen at
the REPL between runs.

### 3.2 The breakout detector

**Mechanism.** With duty (voltage) control, `I ≈ (D·V − K_e·v)/R`. While the
weight is stuck `v = 0` and current tracks duty linearly. At breakout `v` jumps,
so the signature is a **negative** departure from the ramp trend — a step *down*,
not a rise.

**Criterion.** Per-frame mean of masked codes; fit a line to the last `nfit`
means; extrapolate one frame; trigger when the new mean falls more than `thresh`
codes below the prediction, `m` times running. On trigger the Observer calls
`on_trigger` (= `keeper.interrupt`) **directly**, sets `hit`, fills `result`,
and ends its thread. Routing through the scheduler would add a polling hop while
the weight is already moving.

Design points:

- Always reads the **newest complete frame**, never a backlog, so detection lag
  is bounded by `period` however far behind it falls.
- Frame position is unwrapped SEQ, so skipped frames widen the fit's x-spacing
  instead of distorting its slope.
- `thresh=None` disables it: the thread reports `"disabled"` and returns without
  opening the file, `hit` never fires, and callers need no None-checks.
- Observer must `start()` only **after** the first frame exists, since `_run`
  opens the file; earlier and the thread dies silently in `_guard`.

**`cause` is load-bearing.** A detector stop and a `run_s` expiry send the same
`\x03` and look identical in the keeper's bytes, so `dry_run1` returns
`cause ∈ {breakout, elapsed, no first frame, keeper hung, device raised}`.
Record a breakout duty **only** for `"breakout"`.

**Known bias.** Detection lags the physical event by `m` frames plus `period`,
during which the ramp keeps stepping, so breakout *duty* is biased high by
≈ `step × lag / period_ms`. One-signed and computable; subtract it. Height is
unaffected — it is measured independently afterwards.

**Untuned.** `thresh` has no default and must be set per rate (the mean's
variance depends on `nsamp`). Scale of the problem: on the captures in hand the
means rise ~2.5 codes per frame, so a one-frame flat spot gives a residual of
only ~−2.5 codes. Whether that is detectable depends on the residual scatter,
which has **not been measured** — do that first (`frame_means` over a linear
stretch, fit, residual MAD). If MAD ≳ 1 code, the criterion needs multi-frame
differences, at proportional latency cost.

### 3.3 Timing and the offline path

- `read_to_file(..., flush=True)` is **mandatory**: the file is a
  `BufferedWriter` with an 8192 B buffer, so `os.path.getsize` reads 0 for ~8
  frames without it, and both the first-frame trigger and every observer depend
  on it.
- `wait` bounds **latency, not occupancy** — the sleep runs only when
  `in_waiting == 0`.
- The scheduler waits on **first frame arrival in the file** as direct evidence
  the device reached `ping_pong_loop`. Load-bearing details, each a bug first:
  threshold is `FRAME_SIZE` not 0; `flush=True`; subtract `fill_time_s` from
  `run_s` (the first frame is staged only after a full segment converts);
  join the keeper *before* raising, or the device traceback is still inside
  `_read_until`'s local buffer and invisible; unlink the output first.
- `fill_time_s` uses `PAYLOAD_SIZE`, which tracks txbuf but **not** `seg_blen`.
  Correct only while `seg_size == PAYLOAD_LEN`, which `ping_pong_loop` asserts.
- Teardown drains one to three `fill_time_s` before `stop.set()`. `fill_time_s`
  is the frame *production* interval; production is the right quantity.
- `keeper_timeout(run_s, ceiling, disable)` derives the bound, including
  `ceiling/ddu*dt` when `disable` puts `graceful_shutdown` inside the keeper's
  window. Its `startup=5.0` and `margin=5.0` are **arbitrary** — measure
  startup from the "Loop started at t = ..." print and replace them.
- `machine.reset()` once per session at scheduler start; clears peripheral state
  a soft reset does not. Must precede `vsp.get_vsp()`, and `sr.wait_for_repl`
  must cover the re-enumeration.

**Offline.** `load(path, divint, frame_size, check_crc)` is a single pass:
preallocates `(nframes, nsamp)` uint16 to an exact upper bound, writes rows via
`np.frombuffer`, trims, and returns `block[:k].reshape(-1)` as a **view**. It
tolerates the marker prefix, a truncated final frame, and SEQ gaps.

- **Time comes from `divint` and unwrapped SEQ, never from TIME.** `idx` is the
  unwrapped frame position and already absorbs SEQ gaps (`pos += d`), so the
  axis carries the hole; `gaps` is a report, not a correction to apply. TIME's
  right use is a cross-check: regress `time_ms` on `idx` and a step in the
  residual localises frames lost *without* a SEQ discontinuity.
- CRC failures are recorded, not dropped; there is no None fill for corrupt
  frames (uint16 has no sentinel, NaN would force float64) — use the `idx` hole.
- `nsamp` is `(frame_size - HDR_LEN) // WORD_SIZE`, matching what device and
  host actually CRC.
- `frame_means(path, divint, ...)` builds on `load` and writes `seq,mean` rows
  to `{path}_mean.out`. **Note the file writes `seq`, not `idx`**, so with gaps
  its rows are not uniform in time and nothing in the file says so.
- `parse` remains for streaming consumers. Its per-frame `del buf[:frame_size]`
  is O(n²); returning a cursor was agreed and is **not yet implemented**.

---

## 4. Signal chain — findings this session

### 4.1 The plotted axis was wrong

`plot`/`frame_means` defaulted to `divint=FAST_DIVINT` while captures were taken
at other rates, scaling the time axis by the ratio of sample periods (a 20 s run
at `divint=479` plotted as 8 s). **Always pass `divint` explicitly**, and sanity
check that the trace's span equals `run_s`. Several conclusions were drawn from
mis-scaled plots before this was caught; anything inferred from a plot whose span
disagreed with `run_s` should be re-derived.

### 4.2 Large oscillations = PWM-commensurate sampling

Frame means showed growing oscillations at some rates and not others. They
appear when the sample period is commensurate with the 50 µs PWM period:

| divint | Ts | Ts : 50 µs | oscillations |
|---|---|---|---|
| 383 | 8.000 µs | 25/4 | **yes** |
| 250 | 5.229 µs | 2400/251 (251 prime) | no |
| 453 | 9.458 µs | 1200/227 (227 prime) | no |

Both clocks derive from the same XOSC, so these ratios are exact and
non-drifting. At a small-denominator ratio each frame samples the same few
ripple phases rather than sweeping them, the ripple does not average out, and
the slow advance of the pattern phase between frames appears as a large
low-frequency oscillation whose amplitude grows with ripple amplitude, i.e. with
duty. It also explains the dipping envelope in the raw trace, which mechanics
does not.

**Outstanding falsifier:** at fixed `divint=383`, change `nsamp` (via `seg_blen`
or `txbuf`). The beat period in frames is set by `frac(nsamp / 25)` — 4096
gives ~6.25 frames, 2048 gives ~12.5 — and nothing mechanical can depend on the
host frame size.

Two hypotheses were raised and killed in the process (coherent sampling was
prematurely "falsified" against a mis-scaled run; stick-slip was fitted to the
same bad data). **Practical rule until the RC filter exists:** keep
`50 µs / Ts` away from small-denominator rationals. After the filter there is no
ripple left to sample coherently and the constraint disappears.

### 4.3 `dtoa`'s scale is probably wrong by 16

```python
def dtoa(values):  # current, in adc_props.py, now masking
    return ((np.asarray(values) & CODE_MASK) - 173) / 19750
```

19750 is within 0.55% of `65535/3.3 = 19859` — i.e. codes per volt under a
**16-bit** full-scale assumption, while the ADC is 12-bit. If the constants were
derived rather than fitted, the map returns volts/16 and the correct divisor is
`4095/3.3 = 1240.9`, putting a ~2700-code plateau at ~2.03 V instead of 0.042 of
anything. That would also retire the standing "unit unknown / amps was guessed"
question. Confidence ~85%, resting on 3.3 V being the reference.

Discriminator: if the constants came from a fit to measured pairs, the assumed
range never entered and `dtoa` is correct as-is. The offset settles it — 173
codes is 0.139 V at 12-bit, 0.0087 V at 16-bit; the first should match the
measured zero-current offset at duty 0.

**The detector is invariant** under any affine monotone map, so this blocks
reporting, not detection.

---

## 5. Next tasks

1. **RC filter (hardware).** Blocks valid data at every rate, blocks tuning the
   detector on non-aliased signal, and is the only thing between here and real
   measurements.
2. **Measure residual MAD** on a linear stretch and set `thresh` from it (§3.2).
3. **Settle `dtoa`** (§4.3): fitted or derived, fix the divisor, name the unit,
   fix `plot`'s "V" label.
4. **`FAST_DIVINT` is imported but nowhere defined** — `inspection` and
   `scheduler` import it from `adc_consts`, and the firmware's `main` references
   `adc.FAST_DIVINT`. Define and mirror it, or remove the defaults.
5. Run the `nsamp` falsifier for §4.2.
6. Measure `binascii.crc32` at 8 kB on device (one `def`-wrapped line), then
   decide whether to drop the CRC.
7. Confirm `alloc_per_frame` with `gc.mem_alloc()` deltas; raise the scheduled-N
   from 16 toward 256.
8. Replace `startup`/`margin` in `keeper_timeout` with measured values (§3.3).
9. Give `_read_until` a `ReplTimeout` carrying `.partial`, and give its first
   prompt-valve call a timeout — it currently defaults to `inf`, so the keeper
   is **not** in fact bounded by `keeper_tout` if the device is not at a prompt.
10. Cursor instead of `del` in `parse`.
11. Wire `observe` (fault sampler) into a run, or delete it.
12. Settle the PWM-readback question (§2.6) or abandon live-duty recovery.
13. **Weight height** — not in the sample stream. Hand-prompted per segment, or
    a dial indicator with magnetic base (continuous readout, also helps tune the
    detector). Postponed by decision, but it is what validates the detector:
    nothing so far establishes that any observed feature *is* breakout.
14. Analysis step: per segment, write initial duty, breakout duty, height.
15. Multi-height protocol in the scheduler: one `Motor` per session is a hard
    constraint, so height changes happen between runs, not between segments.
16. Sine and other segment forms in the `op` family.

### Deferred / cleanup

- Merge `keeper.py` into `workers.py` — the split was justified by growth that
  landed elsewhere (`keeper_timeout` in `scheduler`, `ReplTimeout` in
  `serial_repl`), leaving a module of one class plus one exception.
- `scheduler.main` is stale: it predates the classes and its device-side prompt
  is syntactically invalid (`ping_pong_loop(dma, buf, segments=..., ramp)`).
- The device's constants guard (`FRAME_LEN - HDR_LEN > PAYLOAD_LEN`) and the
  host's (`FRAME_SIZE < PAYLOAD_SIZE + HDR_LEN`) test **opposite** directions;
  neither catches both. The requirement is equality.
- `sr.run(repl, "usb_data.close()")` → `NameError` (it is local to
  `ping_pong_loop`). Decide separately whether closing is wanted.
- `adc.py` dead imports: `from link import usb_data`, duplicate `import
  uctypes`, empty `_pack_u32_le` stub.
- `vsp.get_vsp()` should accept an already-open `repl` (it calls
  `find_repl_port` itself, so the port is opened twice).
- `Worker.join` returns True for a never-started worker.
- Remove or flag-gate the `_dt`/`_dc` instrumentation once detector work starts.
- Unrecorded modules in `tests/`: `rl_pwm.py`, `test_circuit.py`, `test_repor*`,
  `motor_tes*.py`, `tests.ipynb`.

---

## 6. Standing pitfalls

Each has already cost time.

- **No `print()` inside `ping_pong_loop`.**
- **`step`/`period_ms` are `Ramp`'s, not `Motor`'s.**
- **A renamed loop counter must be renamed in the IRQ handler too**, or the loop
  hangs silently in the `_converted == consumed` spin instead of raising.
- **Mask the index, not the value**, when storing into instrumentation rings;
  and store the `finally` entry at `(consumed + 1) & 0x3f` or it clobbers the
  failing frame. Initialise `prev = time.ticks_us()` before the loop.
- **One malformed line kills a whole paste block**, silently; the traceback is
  unreachable until the keeper is joined. Build prompts as lists.
- **`graceful_shutdown` is slow** and lives inside the keeper's timeout window.
  It also explains the 3–4 s dead window before a re-run: on an abort the paste
  block dies before `mtr.disable()`, so teardown runs it with duty still up and
  the REPL is not at a prompt meanwhile — `find_repl_port` then reports "no REPL
  port found". Falsifier: the window should scale linearly with duty at abort.
  (Unexcluded alternatives: an unclosed `repl` from a `TimeoutError` escaping an
  `except OSError` guard — `TimeoutError` is **not** an `OSError`, though
  `SerialException` is; and ModemManager probing a new node. Discriminate with
  `ls /dev/ttyACM*` and `fuser -v` during the window.)
- Duty state is **percent**, not u16, except at the `_duty_u16` boundary.
- Reading `FIFO` to check flags pops a sample; flags live in `FCS`.
- `ring_size` is 4 bits: `buf_bits <= 15`. txbuf must be `2^k + HDR_LEN`.
- Any timing implying >1.216 MB/s over USB means the assumed sizes are wrong.
- Host names ≠ device names; nothing imports implicitly on the device.
- `link.py` cannot be imported host-side; shared constants are duplicated.
- MicroPython bytearray slice assignment needs a bytes-like object, not a tuple.
- Operator precedence: `HDR_LEN + 1 << n` is `(HDR_LEN + 1) << n`.
- `mpremote cp` needs `resume` and a `:` destination.
- A soft reset (`\x04`) or `machine.reset()` re-enumerates USB; handles go stale.
- `raise`, not `break`, inside the device loop — `finally` owns shutdown.
- An unhandled exception in `boot.py` does **not** halt the device: MicroPython
  prints the traceback and proceeds to `main.py` and the REPL.
- A `'wb'` file is buffered at 8192 B; `os.path.getsize` lies without `flush`.
- The REPL CDC has no Python-level handle. Settled from source; do not re-derive.
- **Always pass `divint` to `load`/`plot`/`frame_means`**; the default silently
  rescales the time axis.
