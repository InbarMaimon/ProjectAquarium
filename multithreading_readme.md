## Two-core scheme (`motor/multithreading.py`)

Core 0 runs the test / application script. Core 1 runs `main()`, the motor
control loop. The cores communicate only through a shared `Board` object.

**No `_thread` locks are used for cross-core communication.** On MicroPython
v1.27.0 / RP2350 (GIL-less `_thread`), a core blocking on, or repeatedly
retrying, a `_thread` lock held by the other core intermittently froze the
board while core 0 was in `time.sleep`. Instead, every shared field has exactly
one writing core, and a waiting core polls.

### Field ownership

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

### Lifecycle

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

### Core-1 states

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

### Usage (core 0)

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

### Rules

1. **One writer per field.** Never write a field from the core that does not own it.
2. **Core 0 never calls `msg.push`; core 1 never calls `tsk.push`.** Each ring has one producer and one consumer. Use `print` for core-0 logging.
3. **No blocking `_thread` lock waits between the cores.** Wait by polling a field.
4. **Core 1 sleeps only with `time.sleep_us(n)`, n ≤ 1000** (`PARK_US`, `dt_step`). Longer delays take a different code path that was not tested here.
5. **Core 0 may use ordinary `time.sleep` / `time.sleep_ms`.**
6. **One core-1 thread at a time.** `turn_on()` refuses until `done == gen`; `stop()` waits for that plus 50 ms before returning.
7. **Keep allocation out of core 1's drive loop.** Heap allocation takes a lock shared by both cores.

### Costs of polling

- **Wake-up latency.** Core 1 sees a start within about `PARK_US` (200 µs); core 0 sees a finished task within its 10 ms poll.
- **Core 1 never idles** while parked: a little extra current, nothing lost, since core 1 is dedicated to the motor.
- **Correctness rests on convention.** Breaking rule 1 or 2 causes silent races, not errors.
