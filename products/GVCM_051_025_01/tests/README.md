# Subproject dependency tree

Host side only. The firmware is a separate tree that shares no imports with this
one; see §4.

## 1. Layout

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

`aquarium.pico2w` is the former `controller/`, which was removed. It holds
everything that describes the board rather than this experiment; the subproject
holds everything specific to the stiction measurement.

The `tests/` folder also contains modules not covered here — `rl_pwm.py`,
`test_circuit.py`, the `test_repor*` files, `motor_tes*.py`, `tests.ipynb`.
Their edges are unrecorded.

## 2. Edges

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
  