import time
import math
import _thread

from .gvcm import Motor, RAMP_STEP
from .waveforms import Waveform

# Cross-core communication uses variables that each have exactly one writing
# core. A core that waits polls a variable.

DT_US   = 1000

class Ring:
    """Single-producer / single-consumer ring.

    Exactly one core may call push(), and exactly one core may call pop().
    `head` is written only by the producer, `tail` only by the consumer.

    overwrite=False: push() refuses when full (returns False). Use for tasks.
    overwrite=True:  push() overwrites the oldest entry. Use for logs; a pop()
                     that races an overwrite may return a newer item.
    """

    def __init__(self, n=32, emptytype=None, overwrite=False):
        self._buf = [emptytype] * n
        self._empty = emptytype
        self._overwrite = overwrite
        self.size = n
        self.head = 0   # producer only
        self.tail = 0   # consumer only

    def push(self, item):           # producer core only
        if not self._overwrite and self.head - self.tail >= self.size:
            return False
        self._buf[self.head % self.size] = item     # store the item first,
        self.head += 1                              # then publish it
        return True

    def pop(self):                  # consumer core only
        h = self.head
        t = self.tail
        if t >= h:
            return self._empty
        if self._overwrite and h - t >= self.size:
            t = h - self.size       # skip entries already overwritten
        item = self._buf[t % self.size]
        self.tail = t + 1
        return item
    
    def pop_all(self):              # consumer core only
        h = self.head
        t = self.tail
        if self._overwrite and t < h - self.size:
            t = h - self.size       # skip entries already overwritten
        out = [self._buf[i % self.size] for i in range(t, h)]
        self.tail = h
        return out
    
    def __repr__(self) -> str:      # read-only, safe from either core
        h = self.head
        k = min(3, h, self.size)
        return str([self._buf[i % self.size] for i in range(h - k, h)])


class TaskRing(Ring):
    """Producer: core 0. Consumer: core 1."""

    def __init__(self, n=32):
        super().__init__(n=n, emptytype=(None, None), overwrite=False)

    def push(self, waveform: Waveform, duration):
        """Push task into ring.

        Args:
            waveform:   standard representation of the abstract required 
            waveform class. Implemented here as a function that accepts 
            particular parameters and returns the corresponding particular wave,
            as a function of time.
            params:     specify the required waveform.
            duration:   ms, duration until waveform run returns.
        """
        item = (waveform, duration)
        if not super().push(item):
            raise RuntimeError("task ring full")
        
    def total_duration(self):
        """Return total duration of tasks in ms.
        """
        h = self.head
        k = min(h, self.size)
        d = 0
        for i in range(h-k, h):
            t = self._buf[i % self.size]
            if t is None:
                raise RuntimeError("None-task was found mid-stack.")
            else:
                d += t[1]
        return d

    def __repr__(self) -> str:      # read-only, safe from either core
        h = self.head
        k = min(h, self.size)
        s = ""
        for i in range(h-k, h):
            t = self._buf[i % self.size]
            if t is None:
                s += str(None)
            else:
                s += t[0].label + " : " + str(t[1]) + "\n"
        return s
    
class Board:
    """Shared state. Each field has exactly one writing core.

    core 0 writes: go, _on (turn_on/turn_off before start / to stop)
    core 1 writes: ack, done
    """

    def __init__(self, cfg, dt_us=DT_US):
        self.cfg    = cfg
        self.mtr    = Motor(**cfg)
        self.msg    = Ring(overwrite=True)     # producer: core 1 only
        self.tsk    = TaskRing()               # producer: core 0 only
        self.dt     = dt_us
        self._on    = False
        self.done   = False
        self.go     = 0     # core 0 increments to start the next task
        self.ack    = 0    # core 1 sets to `go` when that task has finished

    # --- core 0 API ----------------------------------------------------------
    def start_task(self):
        """Start the next task. Returns its sequence number."""
        self.go += 1
        return self.go

    def wait_task(self, seq, timeout=math.inf):
        """Wait until task `seq` has finished."""
        t0 = time.ticks_ms()
        while self.ack < seq:
            if self.done:
                raise RuntimeError("core 1 exited before task finished")
            if time.ticks_diff(time.ticks_ms(), t0) > timeout:
                raise RuntimeError("task timeout")
            time.sleep_ms(100)

    def stop(self, timeout=2000):
        """Stop core 1 and wait for its thread to finish."""
        self._on = False
        t0 = time.ticks_ms()
        
        while not self.done:
            if time.ticks_diff(time.ticks_ms(), t0) > timeout:
                raise RuntimeError("core 1 did not finish")
            time.sleep_ms(10)
        # `done` is set just before the thread returns; leave it time to fully
        # exit before anyone calls start_new_thread again.
        time.sleep_ms(50)

    def turn_on(self):
        if self._on or self.done:
            raise RuntimeError("Board already used; create a new one")
        self._on = True

    def turn_off(self):
        self._on = False

    # --- state ---------------------------------------------------------------
    def is_on(self):
        return self._on

    def get_duty(self):
        return self.mtr.duty


PARK_US  = 200          # park poll interval
MAX_T_MS  = 536_870_912  # ticks_ms deadlines are valid for < 2**29 ms (~6.2 days)

def main(board: Board, seen: int):
    """Control loop for core 1.

    On core 0, before starting the thread:
        board.turn_on()
        _thread.start_new_thread(main, (board, board.go))

    `seen` is board.go sampled on core 0, so a start_task() issued before this
    thread is running is not lost.

    board.ack = n means task n ran for its full duration. A task that is
    aborted (stop, run timeout, exception) or never existed (empty ring) is
    not acknowledged; core 1 exits and wait_task() raises on board.done.

    Args:
        board:      an object that facilitates the switches and metadata that 
            the run needs.
        seen:       board.go at thread creation.
        dt_step_us: microseconds between drive steps.
    """
    mtr = board.mtr
    msg = board.msg

    try:
        T = board.cfg["timeout"]
        if T is None:
            T = math.inf
        limited = (T != math.inf)
        if limited and T > MAX_T_MS:
            raise ValueError("cfg['timeout'] exceeds %d s" % MAX_T_MS)
        t_end = time.ticks_add(time.ticks_ms(), int(T)) if limited else 0
        t0 = time.ticks_ms()
        while True:
            # Park until core 0 starts a task, stops the run, or the run times out.
            while True:
                if not board.is_on():
                    return
                if limited and time.ticks_diff(t_end, time.ticks_ms()) <= 0:
                    msg.push("motor: run timeout while idle.")
                    return
                go = board.go
                if go < seen:
                    raise ValueError("more tasks acknowledged taken than acknowledged given (seen=%d, go=%d)." % (seen, go))
                if go > seen:    # onset when there are tasks to do.
                    break
                time.sleep_us(PARK_US)

            wf, T_task = board.tsk.pop()    # type: ignore
            if wf is None:
                msg.push("motor: task %d requested but none queued. Exit." % seen)
                return
            seen += 1

            t_left = MAX_T_MS - (time.ticks_diff(time.ticks_ms(), t0))
            if T_task > t_left:
                raise ValueError("task duration exceeds %d s" % t_left)

            mtr.set_wave(wave=wf, setpoint=0)
            if mtr.wave is None:
                raise RuntimeError("mtr.wave is None after set_wave")
            msg.push(
                f"motor: task {seen}: waveform {mtr.wave.label}\n"
                f"\tparams: {mtr.wave.params}\n"
                f"\tduration: {T_task}s.")

            msg.push("enabling motor...)")
            mtr.enable()
            msg.push("motor enabled.)")

            # Drive loop
            t_f = time.ticks_add(time.ticks_ms(), int(T_task))
            while True:
                if not board.is_on():
                    msg.push("motor: task %d aborted by stop." % seen)
                    return
                now = time.ticks_ms()
                if limited and time.ticks_diff(t_end, now) <= 0:
                    msg.push("motor: task %d aborted by run timeout." % seen)
                    return
                if time.ticks_diff(t_f, now) <= 0:
                    break
                mtr.drive()
                time.sleep_us(board.dt)

            board.ack = seen
            msg.push("motor: task %d finished." % seen)

    except Exception as e:
        msg.push("motor: core 1 raised: %r" % (e,))

    finally:
        try:
            mtr.disable()
            msg.push("motor: motor was disabled.")
        except Exception as e:
            msg.push("motor: disable failed: %r" % (e,))
        finally:
            msg.push("Core 1 finished.")
            board.done = True
