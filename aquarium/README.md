The loop that must be interruptible goes on the core that can actually be interrupted. Ctrl-C reaches core 0 only, so the CDC loop is stoppable by the normal mechanism and the motor loop — which can't be signalled that way — never needs to be.

It also collapses the cross-core config problem. Core 0 owns SPI0 and `p.cfg`; core 0 is also where REPL statements execute. Config application is serialised by construction, and nothing about the CDC crosses between cores. The slot mechanism is then only needed for motor commands.

## Ownership rules

1. **Core 0 owns SPI0 and `p.cfg`.** Core 1 never touches the CDC. Follows from the loop and the REPL sharing core 0.
2. **Core 1 owns the motor.** Reached only through the command slot and the stop flag.
3. **Sole reader per port.** Commander is the only caller of `repl.read`; later, Listener is the only caller of `data.read`. Anything else that reaches the REPL is write-only.
4. **Either core may post a stop; neither may post a start.** Starting is the host's, through the Commander.
5. **`config.py` is imported, not mirrored.** It has no device-only imports, so the host imports it from the firmware tree directly. This is the one host→firmware edge, and it exists specifically to avoid the hand-kept duplication that bit GVCM. Keeping it valid means `config.py` must never grow a `machine` import.

## Cross-core protocol

Two module-level objects in a device-side `shared.py`, no locks:

- `stop` — `bytearray(1)`. Either core sets `stop[0] = 1`; both poll it. Single-element assignment needs no lock under any threading model.
- `cmd` — a one-slot reference. Core 0 assigns a tuple; core 1 takes it and assigns `None` back. One pending command at a time; core 0 sees `None` as "accepted". No read-modify-write, so no lock.

Cooperative granularity is one loop iteration on each side.

## Device side

| module | role | status |
|---|---|---|
| `config.py` | register images, wiring, constants | exists, unchanged |
| `pcap.py` | `Pcap`, bus, framing | exists, unchanged |
| `kernels.py` | timing-critical probes that cannot move host-side | new, extracted from `tests.py`/`probes.py` |
| `shared.py` | `stop`, `cmd` | new, trivial |
| `loop.py` | core-0 acquisition loop | later, with the data port |
| `motor.py` + core-1 loop | drive table playback | later |

`kernels.py` holds `measure_olf`, `olf_scaling_check`, `watch_pcaux`, `probe_pcaux_pulldown` — each callable in one statement, returning a value the host parses. The host module for these is a caller, not a reimplementation.

Every device-side loop needs a `finally` that sets `stop`, deasserts CS and calls `bringdown()`. Ctrl-C lands at an arbitrary bytecode boundary, so a partial SPI transaction with CS left asserted is reachable.

## Host side

Under `products/<rig>/cdc/`, reusing `aquarium.pico2w.serial_repl`:

| module | role |
|---|---|
| `commander.py` | sole REPL reader; send statement, await prompt, raise `DeviceError` on traceback or timeout |
| `remote.py` | `RemotePcap` — one method per `Pcap` method, each a statement plus a parse |
| `probes.py` | rewritten against `RemotePcap`; the four kernels become one-line calls |
| `tests.py` | same; `monitor` becomes a host-side display over repeated `read_results()` |
| `frames.py`, `listener.py`, `analysis.py` | later, with the data port |

`monitor` is the one piece deliberately built as a thin display over Commander calls rather than a poll loop inside the transport, so it retargets onto the Listener without a rewrite.

## This session

1. `commander.py` — the protocol and its error taxonomy.
2. `remote.py` — the proxy, and deciding its reply format (a `repr` the host `ast.literal_eval`s is the tractable choice).
3. `kernels.py` extraction.
4. `probes.py` and `tests.py` rewritten.

`shared.py`, `loop.py` and the motor are not in scope but the rules above are, so nothing built now blocks them.

One thing to verify before relying on core 1 for real parallelism: whether the RP2 MicroPython port enables the GIL. If it does, the two cores interleave bytecode rather than running concurrently, and a busy motor loop steals time from the CDC loop. I don't know the current state of that flag with confidence and it's checkable directly on your device — run a tight counting loop on each core and see whether the combined throughput is additive or flat.
