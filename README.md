# Project Aquarium

**Purpose:** measure interaction between surfactants and capillary waves (ripples).

---

## Contents

- [Project Aquarium](#project-aquarium)
  - [Contents](#contents)
  - [1. Repository structure](#1-repository-structure)
  - [2. Getting started](#2-getting-started)
    - [2.1 Prerequisites](#21-prerequisites)
    - [2.2 Python environment](#22-python-environment)
    - [2.3 Firmware type stubs](#23-firmware-type-stubs)
      - [Verifying](#verifying)
    - [2.4 Silicon register constants](#24-silicon-register-constants)
      - [Notes](#notes)
    - [2.5 Editor setup](#25-editor-setup)
      - [Other editors](#other-editors)
    - [2.5 Loading firmware onto the device](#25-loading-firmware-onto-the-device)
  - [3. Hardware](#3-hardware)
    - [3.1 The rig](#31-the-rig)
    - [3.2 Wiring and pinout](#32-wiring-and-pinout)
    - [3.3 Signal chain](#33-signal-chain)
    - [3.4 Transfer rate — summary](#34-transfer-rate--summary)
  - [4. Code — two branches](#4-code--two-branches)
    - [4.1 Shared code](#41-shared-code)
    - [4.2 Firmware (device side)](#42-firmware-device-side)
    - [4.3 Host side (controller)](#43-host-side-controller)
    - [4.4 multithreading scheme (`motor/multithreading.py`)](#44-multithreading-scheme-motormultithreadingpy)
      - [Field ownership](#field-ownership)
      - [Lifecycle](#lifecycle)
      - [Core-1 states](#core-1-states)
      - [Usage (core 0)](#usage-core-0)
      - [Rules](#rules)
      - [Costs of polling](#costs-of-polling)
      - [Notes](#notes-1)
  - [5. Products and experiments](#5-products-and-experiments)
  - [6. Data and results](#6-data-and-results)

---

## 1. Repository structure

| path | contents |
| --- | --- |
| `aquarium/` | host-side library; board-facing code shared across products |
| `archive/` | junk that I don't have the heart to delete |
| `binder/` | *(to be written)* |
| `data_proc/` | processed data |
| `data_raw/` | raw measurements |
| `design/` | CAD, diagrams |
| `docs/` | theory |
| `firmware/` | software that runs on the controller; see [§4.2](#42-firmware-device-side) |
| `images/` | photos of setup |
| `notes/` | lab notes |
| `products/` | part-specific: vendor material, testing packages at `<part>/tests/` |
| `reports/` | presentations, sum-ups |
| `results/` | figures, tables |
| `sandbox/` | scratch work, simulators |

Where a given piece of code belongs: `aquarium/` if it describes the board and
outlives any one experiment, `products/<part>/tests/` if it exists to exercise a
particular part. See [§5](#5-products-and-experiments).

---

## 2. Getting started

### 2.1 Prerequisites

*(to be written: OS, Python version, MicroPython image, udev rules.)*

### 2.2 Python environment

*(to be written: venv creation, requirements, editable install.)*

### 2.3 Firmware type stubs

`firmware/` is checked against MicroPython stubs rather than CPython. The stubs are
generated, not committed — `firmware/typings/` is gitignored.

After a fresh clone, or after changing `STUB_VERSION`:

```
make stubs
```

Then reload your editor window.

This wipes and reinstalls `firmware/typings/` from PyPI at the version pinned in the
`Makefile`. `STUB_VERSION` is the single source of truth; it should track the MicroPython
release actually flashed to the device (currently v1.27.0).

Two things the target guards against:

- The install must **not** use `--no-deps`. The port stubs pull in
  `micropython-stdlib-stubs`, which supplies the `stdlib/` tree that Pyright's
  `typeshedPath` reads. Without it, `machine` still resolves and everything looks fine,
  but `os`, `sys`, `json`, and `struct` silently fall back to CPython's typeshed. The
  target asserts `stdlib/` exists and fails loudly if it doesn't.
- `firmware/typings/` is destroyed on every run. Hand-written stubs belong in
  `firmware/stubs/`, which is committed and resolved via `extraPaths`.

#### Verifying

After `make stubs` and a window reload, in a firmware file:

| Hover | Should show |
| --- | --- |
| `machine.Pin` | MicroPython stub, with docstring |
| `time.sleep_ms` | resolves (does not exist in CPython) |
| `os.getcwd` | present, while `os.walk` is absent |

A yellow `reportMissingModuleSource` warning on `import machine` is expected and
suppressed by config — the implementation lives in the firmware image, not on disk.

### 2.4 Silicon register constants

`aquarium/pico2w/` holds the RP2350 register map. Unlike the stubs these are generated
*and* committed — a clean checkout must typecheck without network.

After possibly changing `SDK_TAG` or `PERIPHS` inside the `MakeFile` to updated values:

```
make regs
```

This pulls the pico-sdk register descriptions at the pinned tag into `.cache/`
(gitignored) and regenerates three modules. `rp2350_regs.py` comes from `RP2350.svd`
and carries peripheral bases, register offsets, and field LSB/mask pairs for the
peripherals named in `PERIPHS`. `rp2350_dreq.py` and `rp2350_addressmap.py` are scraped
from the corresponding headers, because the SVD carries neither. `SDK_TAG` is the single
source of truth; it should track the SDK generation the silicon facts were taken from
(currently 2.1.1). Names match pico-sdk's own generated headers exactly, so any value
can be diffed against `hardware/regs/<peripheral>.h` without translation.

Two things the target guards against:

- A `SDK_TAG` bump that silently changes a mask. `make regs-check` regenerates and fails
  if the committed output moved. Run it in CI — otherwise the first symptom is a DMA
  channel that will not arm, several sessions later.
- Hand-editing. The generated modules carry a `DO NOT EDIT` banner and are rewritten in
  full on every run. Constants that are *ours* rather than Raspberry Pi's — `MAGIC`,
  `HDR_LEN`, `TXBUF_DEFAULT`, pin numbers — belong in `adc_consts.py` / `link_consts.py`
  / `motor_consts.py` and are still mirrored by hand. This target replaces only the
  silicon half of that duplication.

The output is ~450 kB and host-only. Firmware takes a smaller subset via a separate
target with its own `FW_PERIPHS`; do not copy `rp2350_regs.py` to the device.

#### Notes
- Currently the Makefile creates mostly redundant content. Can and should be much reduced once the project stands, for clarity.

### 2.5 Editor setup

**Open `ProjectAquarium.code-workspace`, not the folder.** Opening the directory appears
to work and fails quietly.

The repo is two separate type-checking projects that share one workspace:

- **host** — root, CPython 3.14, excludes `firmware/`
- **firmware** — MicroPython, its own stdlib via `typeshedPath`

They cannot be merged. `typeshedPath` and `pythonVersion` have no per-directory scope, so
pointing the checker at MicroPython's stdlib would apply it to host code as well.

Pylance only reads `pyrightconfig.json` at the root of a *workspace folder* — it does not
search upward from each file. `firmware/` must therefore be registered as its own folder
in the `.code-workspace`, or its config is ignored entirely.

#### Other editors

The configuration lives in two standard Pyright files:

- `pyproject.toml` → `[tool.pyright]` (host)
- `firmware/pyrightconfig.json` (firmware)

Neither is VS Code specific. Neovim, Helix, and Zed treat `pyrightconfig.json` as a root
marker and detect the firmware project per-buffer with no extra setup. The
`.code-workspace` file exists only because VS Code lacks that behaviour.

Pylance is licensed for VS Code and its derivatives. Elsewhere — and in CI — use
[basedpyright](https://github.com/DetachHead/basedpyright), which reads the same files:

```
basedpyright --project .
basedpyright --project firmware
```

### 2.5 Loading firmware onto the device

*(to be written: `mpremote` copy sequence, what needs a reset, re-enumeration
behaviour, which paths on the device the copy must match.)*

---

## 3. Hardware

### 3.1 The rig

*(to be written: what is being measured, the parts involved.)*

### 3.2 Wiring and pinout

*(to be written.)*

### 3.3 Signal chain

*(to be written: sense circuit, code-to-physical-units calibration,
anti-alias filtering and what it currently blocks.)*

### 3.4 Transfer rate — summary

Sample data moves ADC FIFO → DMA → ring buffer → staged frame → CDC TX ring → USB →
host tty → file. Two things bind the achievable sample rate: USB transport, and the
CPU time available per segment.

**Transport.** Measured device-side, host-confirmed:

| txbuf = write length | rate |
|---|---|
| 1036 | ~500 kB/s |
| 2060 | ~630 kB/s |
| 4108 | ~730 kB/s |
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

**Current operating point:** txbuf 8204, `div_int=150` (636 kB/s), `seg_blen=2`, runs with headroom and with sampling rate coprime to conversion rate, to prevent synchronous aliasing. The 

PWM and the sampler seem to use the same clock (ticking at 48MHz).

**Sanity check for any timing measurement:** a frame time implying more than
1.216 MB/s means the assumed `txbuf` or `seg_size` is wrong.

---

## 4. Code — two branches

The code splits into a device side and a host side that share no imports, only
duplicated constants. *(Overview to be written: what crosses the USB boundary,
which side owns which decision.)*

### 4.1 Shared code

There is none, by construction. Can be changed by adding relevant paths to
`extraPaths: ["stubs"]`, inside `firmware/pyrightconfig.json`. Currently
constants needed on both sides are therefore **duplicated by hand**, not shared:
the host's mirrors live in `aquarium/pico2w/` and must be kept in step with the
firmware modules they mirror.

### 4.2 Firmware (device side)

*(to be written: module layout — `adc.py`, `link.py`, `cdc/`, `motor/`,
`boot.py`/`main.py` startup order — and the acquisition loop's contract.)*

### 4.3 Host side (controller)

Two layers. `aquarium/pico2w/` holds board-facing code reused by every product —
port discovery, REPL transfer, constant mirrors, ADC properties. Each product's
`tests/` package holds what is specific to that part, and documents itself; for
the VCM rig that is
[`products/GVCM_051_025_01/tests/README.md`](products/GVCM_051_025_01/tests/README.md),
which carries the module layout, the import rules, and the full dependency tree.

*(Still to be written: the thread model — keeper, listener, observer,
scheduler — at a level above any one product.)*

### 4.4 multithreading scheme (`motor/multithreading.py`)
Core 0 runs the test / application script. Core 1 runs `main()`, the motor
control loop. The cores communicate only through a shared `Board` object.

**No `_thread` locks are used for cross-core communication.** On MicroPython
v1.27.0 / RP2350 (GIL-less `_thread`), a core blocking on, or repeatedly
retrying, a `_thread` lock held by the other core intermittently froze the
board while core 0 was in `time.sleep`. Instead, every shared field has exactly
one writing core, and a waiting core polls.

#### Field ownership

| Field | Written by | Read by | Meaning |
| --- | --- | --- | --- |
| `go` | core 0 | core 1 | count of tasks started; `start_task()` increments it |
| `_on` | core 0 | core 1 | run enabled; `turn_off()` / `stop()` clear it |
| `gen` | core 0 | core 0 | thread generation; `turn_on()` increments it |
| `_go0` | core 0 | core 0 | `go` at the start of the current generation |
| `ack` | core 1 | core 0 | sequence number of the last task that ran to completion |
| `done` | core 1 | core 0 | generation of the last core-1 thread that exited |
| `tsk` (`TaskRing`) | core 0 pushes | core 1 pops | task queue: FIFO, `push` raises when full |
| `msg` (`Ring`, overwrite) | core 1 pushes | core 0 reads | log: FIFO, oldest entries dropped on overflow |

```
                   Board (shared state)
                ┌───────────────────────┐
  Core 0   ───► │ go, _on, gen          │ ───►  Core 1
  main     ───► │ tsk ring   (tasks)    │ ───►  motor loop
  thread   ◄─── │ ack, done             │ ◄───
           ◄─── │ msg ring   (log)      │ ◄───
                └───────────────────────┘
```

Arrows point from the writing core to the reading core.

#### Lifecycle

```mermaid
sequenceDiagram
    participant C0 as Core 0
    participant B as Board
    participant C1 as Core 1 (main)
    C0->>B: tsk.push(...) for each task
    C0->>B: gen = turn_on()
    C0->>C1: start_new_thread(main, (board, board.go, gen))
    loop each task
        C0->>B: seq = start_task()   (go += 1)
        C1->>B: park: poll until go > seen
        C1->>B: tsk.pop()
        Note over C1: drive until the task deadline
        C1->>B: ack = seen
        C0->>B: wait_task(seq): poll until ack >= seq
    end
    C0->>B: stop()   (_on = False)
    C1->>B: mtr.disable(), then done = gen
    C0->>B: poll until done == gen, then wait 50 ms
```

#### Core-1 states

```mermaid
stateDiagram-v2
    [*] --> Park
    Park --> Drive: go > seen (seen += 1, pop task)
    Drive --> Park: task deadline reached (ack = seen)
    Park --> Exit: stop, or run timeout
    Drive --> Exit: stop, or run timeout
    Park --> Exit: go > seen but ring empty
    Park --> Exit: go < seen (bug, raises)
    Drive --> Exit: exception
    Exit --> [*]: mtr.disable(), done = gen
```

An aborted task is never acknowledged: core 1 exits instead, and `wait_task()`
raises once `done == gen`.

#### Usage (core 0)

```python
board = mtd.Board(cfg)
board.tsk.push(motor.waveforms.ramp, params=(dps, di, target), duration=1)
board.tsk.push(motor.waveforms.sine, params=(av, amp, cycle_ms), duration=1)

gen = board.turn_on()                          # refuses if the previous thread has not exited
_thread.start_new_thread(mtd.main, (board, board.go, gen))

seq = board.start_task()                       # refuses if a task is running or none is queued
board.wait_task(seq, timeout_ms=3000)          # raises on timeout or if core 1 exited

seq = board.start_task()
# ... other core-0 work, ordinary time.sleep is fine ...
board.wait_task(seq, timeout_ms=3000)

board.stop()                                   # waits for core 1 to exit; Board is reusable afterwards
print(board.msg)
```

#### Rules

1. **One writer per field.** Never write a field from the core that does not own it.
2. **Core 0 never calls `msg.push`; core 1 never calls `tsk.push`.** Each ring has one producer and one consumer. Use `print` for core-0 logging.
3. **No blocking `_thread` lock waits between the cores.** Wait by polling a field.
4. **Core 1 sleeps only with `time.sleep_us(n)`, n ≤ 1000** (`PARK_US`, `dt_step`). Longer delays take a different code path that was not tested here.
5. **Core 0 may use ordinary `time.sleep` / `time.sleep_ms`.**
6. **One core-1 thread at a time.** `turn_on()` refuses until `done == gen`; `stop()` waits for that plus 50 ms before returning.
7. **Keep allocation out of core 1's drive loop.** Heap allocation takes a lock shared by both cores.

#### Costs of polling

- **Wake-up latency.** Core 1 sees a start within about `PARK_US` (200 µs); core 0 sees a finished task within its 10 ms poll.
- **Core 1 never idles** while parked: a little extra current, nothing lost, since core 1 is dedicated to the motor.
- **Correctness rests on convention.** Breaking rule 1 or 2 causes silent races, not errors.

#### Notes
- time convention is ms for most purposes (default), and us (microseconds) for short holds/sleeps.

---

## 5. Products and experiments

Each part gets a folder under `products/<part>/`. Inside it, a `tests/` package
holds everything used to exercise that part and not shipped as library code:
run procedures, offline analysis, notebooks, captured data. Each `tests/`
package carries its own `README.md`, documenting the modules it defines and how
they depend on each other.

| product | tests package | covers |
| --- | --- | --- |
| `GVCM_051_025_01` | [`products/GVCM_051_025_01/tests/README.md`](products/GVCM_051_025_01/tests/README.md) | VCM stiction rig: framing, the keeper/listener/observer/scheduler threads, breakout detection, offline `load`/`plot` |
| `PCAP04-Development-Kit` | *(none yet)* | capacitance front-end; vendor material under `sciosense/` |
| `raspberry_pi_pico_2w` | `products/raspberry_pi_pico_2w/tests/` | board bring-up |

The division of labour: code that describes the *board* lives in
`aquarium/pico2w/` and is reused across products; code that describes a *part*
or a particular measurement lives in that part's `tests/` package. Firmware for
the controller is separate again, under `firmware/` — see
[§4.2](#42-firmware-device-side).

*(Still to be written: how a measurement run is started and recorded end to end.)*

---

## 6. Data and results

*(to be written: `data_raw` versus `data_proc` conventions, file naming, what is
committed and what is not.)*
