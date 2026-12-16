# Subproject dependency tree

Host side only. The firmware is a separate tree that shares no imports with this
one; see §4.

## Layout

```
aquarium/
└── pico2w/                     device-facing host code, shared across products
    ├── adc_consts.py           mirror of the firmware adc.py constants
    ├── link_consts.py          mirror of the firmware link.py constants
    ├── adc_props.py            dtoa, sample_period_s, code-space constants
    ├── serial_repl.py          port discovery, paste-mode transfer, read_to_file
    └── vsp.py                  REPL + data port pair discovery

products/GVCM_051_025_01/tests/     the subproject
    ├── frames.py               frame layout, framing primitives, streaming parse
    ├── workers.py              Worker base, Listener
    ├── keeper.py               Keeper, DeviceError
    ├── observers.py            observe (faults), Observer (breakout detector)
    ├── inspection.py           load, plot, frame_means
    ├── scheduler.py            dry_run1, main
    └── data/                   captures and their _mean.out files
```

`aquarium.pico2w` holds everything that describes the board rather than this experiment; the subproject
holds everything specific to the stiction measurement.

The `tests/` folder also contains modules not covered here.

## Usage

Three loops: getting code onto the device, taking a run, looking at what came
back. Paths below are relative to the repo root.

### Loading code onto the device

```
cd firmware
mpremote resume cp -r adc.py link.py boot.py \
                      main.py serial_repl.py \
                      motor cdc :
cd ..
mpremote
```

`resume` suppresses the auto soft-reset on the copy; the bare `mpremote` that
follows connects, soft-resets, and so re-runs `boot.py` and `main.py` — which is
the reload. Without a reset the old modules stay in `sys.modules` and the copy
has no effect.

Do not copy `stubs/`, `comm/mystubs/`, `pyrightconfig.json` or `README.md`: they are
host-side only and waste flash.

Leave the shell with **Ctrl-]**, not Ctrl-D. Ctrl-D soft-resets, `boot.py`
reconfigures USB, the tty node re-enumerates under mpremote, and mpremote's own
teardown raises `OSError: [Errno 5]`. Harmless, but noisy.

### Taking a run

`dry_run1` is a function, not a script — drive it from a notebook or a REPL:

```python
from products.GVCM_051_025_01.tests import scheduler

res = scheduler.dry_run1(
    "products/GVCM_051_025_01/tests/data/run_001.bin",
    run_s=20.0,        # wall-clock ceiling on the segment
    divint=453,        # 9.46 µs/sample; see the note on rates below
    seg_blen=2,        # 4 segments — the maximum at txbuf 8204
    ceiling=8.0,       # duty cap, percent
    step=0.02, period_ms=50,   # Ramp parameters, not Motor's
    thresh=None,       # None = no detector; a number arms it, in ADC codes
    verbose=True,
)
```

It hard-resets the board, rediscovers both ports, initialises the ADC and DMA,
starts the Listener and Keeper, waits for the first frame, and then ends the run
on whichever comes first — a detected breakout or `run_s`.

Read `res["cause"]` first. It is one of `breakout`, `elapsed`, `no first frame`,
`keeper hung`, `device raised`. **Record a breakout duty only when it is
`breakout`**; a detected stop and an elapsed run send the same `\x03` and are
otherwise indistinguishable. `res["repl"]` holds the device's captured output,
`res["breakout"]` the detector's report, `res["frames"]` the count written.

Between segments: change the weight's height by hand, then call `dry_run1`
again. Duty changes happen at the REPL between runs, never mid-run — the device
reads nothing but `\x03` inside the acquisition loop.

### Looking at the data

```python
from products.GVCM_051_025_01.tests import inspection

d = inspection.load("…/data/run_001.bin", divint=453)   # dict of arrays
inspection.plot("…/data/run_001.bin", divint=453)       # volts against seconds
m = inspection.frame_means("…/data/run_001.bin", divint=453)  # per-frame means
```

**Always pass `divint`.** The default is a constant, not the rate of the file,
and a mismatch silently rescales the time axis by the ratio of sample periods —
a 20 s run plots as 8 s. Sanity check: the trace's span must equal `run_s`.

`load` returns `words`, `volts`, `err`, `t`, `seq`, `idx`, `time_ms`, `gaps`,
`bad_crc`, `n_err`, `dt`. Use `idx` — the unwrapped frame position — for
anything positional; `seq` wraps, and the frame's `TIME` field dates staging
rather than conversion. `frame_means` also writes `{path}_mean.out`.

### Arming the detector

`thresh` is in ADC codes, below a one-frame linear extrapolation, and has no
sensible default: the frame mean's variance depends on the payload size. Set it
from data —

```python
import numpy as np
m = inspection.frame_means(path, divint=453)
sl = slice(a, b)                            # a clean stretch of the ramp
p  = np.polyfit(m["idx"][sl], m["mean"][sl], 1)
r  = m["mean"][sl] - np.polyval(p, m["idx"][sl])
print(np.median(np.abs(r - np.median(r))))  # residual MAD, in codes
```

— then pass `thresh` at a few MAD, with `nfit` (fit window) and `m`
(consecutive breaches) left at their defaults to start. Detection lags the
physical event by `m` frames plus the poll period, during which the ramp keeps
climbing, so the recorded breakout duty is biased high by about
`step × lag / period_ms`; subtract it.

### Changing the streaming rate

`divint` is a per-run argument. `txbuf` is not — it is device state:

```python
from aquarium.pico2w import serial_repl as sr
repl, _ = sr.find_repl_port()
sr.run(repl, "open('txbuf.cfg','w').write('4108')")
sr.hard_reset(repl)
```

Then set `link_consts.TXBUF_DEFAULT` to match, or every frame on the host fails
to align. Legal values are `2^k + 12` only: 1036, 2060, 4108, 8204. Raising
`txbuf` also lowers the `seg_blen` ceiling one for one (`buf_bits ≤ 15`).

On choosing `divint`: keep the sample period away from small-denominator ratios
with the 50 µs PWM period. Commensurate rates sample the same few ripple phases
every frame instead of sweeping them, and the ripple shows up as a large slow
oscillation in the frame means. `divint=383` (8.00 µs, ratio 25/4) is bad;
`250` and `453` are clean. This constraint disappears once the anti-alias filter
exists.

#### Notes
- To prevent sampling artefacts, it is strongly suggested that `divint`+1 will be chosen to be coprime to the ADC conversion rate, and far from a harmonic.

### Talking to the motor directly

```python
sr.run(repl, ["import motor", "from motor.tests import cmd_status as status",
              "mtr = motor.Motor(duty=0, ceiling=8)", "mtr.enable()",
              "mtr.set_duty(3.0)", "print(status(mtr, None))"])
```

One `Motor` per session — a second instance double-claims GP0–GP2. `disable()`
ramps the duty down at 1 s per percent, so it is slow from a high duty and will
sit inside any timeout you have set around it.

## Edges

Read `A → B` as "A imports B". Leaves first. `pico2w` names are absolute,
subproject names relative.

| module | imports (internal) | imports (external) |
|---|---|---|
| `pico2w.adc_consts` | — | — |
| `pico2w.link_consts` | — | — |
| `pico2w.serial_repl` | — | `serial`, `glob`, `math`, `threading`, `time` |
| `pico2w.adc_props` | `.adc_consts` | `numpy` |
| `pico2w.vsp` | `.serial_repl` | `serial`, `glob`, `time`, `typing` |
| `frames` | `pico2w.adc_consts`, `pico2w.link_consts` | `io`, `math`, `typing`, `zlib` |
| `workers` | `pico2w.serial_repl`, `pico2w.adc_props`, `pico2w.adc_consts`, `.frames`  | `os`, `threading`, `time`, `numpy` |
| `inspection` | `pico2w.adc_consts`, `pico2w.adc_props`, `.frames` | `numpy`, `matplotlib`, `zlib` |
| `scheduler` | `pico2w.serial_repl`, `pico2w.vsp`, `pico2w.adc_consts`, `.frames`, `.workers` | `os`, `threading`, `time`, `serial` |

Depth, from the roots:

```
scheduler
├── keeper ──────── workers ──── pico2w.serial_repl
├── observers ───── workers
│   ├── frames ──── pico2w.adc_consts, pico2w.link_consts
│   └── pico2w.adc_props ─ pico2w.adc_consts
├── pico2w.vsp ──── pico2w.serial_repl
└── frames

inspection            (not imported by scheduler; entered by hand after a run)
├── frames
└── pico2w.adc_props
```

`scheduler` is the only root. `inspection` is a second, independent root: it
reads finished files and imports nothing that touches a port, so it runs with no
hardware attached.

Every edge from the subproject into `aquarium` points at `pico2w`, and none
returns. A second product measuring the same board reuses `pico2w` untouched.

## 3. Rules the tree encodes

- **Acyclic, and the direction is fixed.** Board facts → framing → workers →
  run control. Nothing below `scheduler` may import `scheduler`; nothing below
  `workers` may know about threads other than its own.
- **`frames` is the only definition of the wire format.** Both the live path
  (`observers`) and the offline path (`inspection`) go through it, so a frame
  layout change has exactly one edit site on the host.
- **`serial_repl` owns bytes, `keeper` owns meaning.** Anything that interprets
  what came back from the device — `b'Traceback'`, timeouts, partial output —
  belongs in `keeper`, not in `serial_repl` and not inlined in `scheduler`.
- **Reader uniqueness is a tree property.** `Listener` is the sole caller of
  `data.read`; `Keeper` is the sole caller of `repl.read`. `sr.interrupt` is
  write-only, which is what lets `Observer` and `scheduler` reach the REPL port
  without violating that.
- **No observer terminates a run.** `observers` imports nothing that can stop
  anything; it calls an injected `on_trigger` and exits.
- **`pico2w` is host-side and imports numpy**, so nothing in it may ever be
  copied to the device. The firmware mirrors of its constants are hand-kept.

### Import form

Within the subproject, explicit relative imports (`from .frames import ...`).
Bare `import frames` is not equivalent — Python 3 removed implicit relative
imports, so it resolves only when `tests/` is itself on `sys.path`, and breaks
as soon as anything imports the subproject by its dotted path.

Consequences:

- Run modules as `python -m products.GVCM_051_025_01.tests.scheduler`, not
  `python scheduler.py`.
- `tests.ipynb` has no package context, so `from . import scheduler` fails
  there; import the full dotted path, or put the subproject directory on
  `sys.path` in the first cell.
  
