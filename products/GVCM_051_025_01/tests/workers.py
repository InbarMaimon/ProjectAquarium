"""Thread-owning run participants: the base and the Listener.

A Worker owns exactly one thread, a stop Event, and whatever it read or
raised. Nothing here decides when a run ends; the scheduler does.
"""
import os
import threading
import time
import numpy as np
from serial import Serial

from aquarium.pico2w import serial_repl as sr
from aquarium.pico2w.adc_consts import WORD_SIZE
from aquarium.pico2w.adc_props import CODE_MASK, sample_period_s

from .frames import (
    FRAME_SIZE, HDR_LEN, MAGIC_LE, MAGIC_SIZE,
    _find_phase_f, get_seq
)

class DeviceError(RuntimeError):
    """A traceback came back from the device."""


class Worker:
    """One thread, one stop Event, one place for the exception that ended it."""

    def __init__(self, stop=None):
        self.stop = stop if stop is not None else threading.Event()
        self.thread = None
        self.err = None

    def _run(self):
        raise NotImplementedError

    def _guard(self):
        try:
            self._run()
        except Exception as e:
            self.err = repr(e)

    def start(self):
        if self.thread is not None:
            raise RuntimeError(f"{type(self).__name__} already started.")
        self.thread = threading.Thread(target=self._guard, daemon=True)
        self.thread.start()
        return self

    def is_alive(self):
        # If the thread doesn't exist, return False without checking its state.
        return self.thread is not None and self.thread.is_alive()

    def join(self, timeout=None):
        if self.thread is not None:
            self.thread.join(timeout)
        return not self.is_alive()


class Keeper(Worker):
    """The Keeper: runs a paste block on the device and owns the device error 
    channel.

    Blocks in sr.run on the REPL port. Sole reader of that port.

    A device-side traceback is not a host exception. The MCU prints it and returns
    to the prompt, so sr.run returns normally and the traceback is in the captured
    bytes. Every check for that lives here.
    """

    def __init__(self, repl:Serial, code:str|list, timeout=30.0):
        super().__init__()
        self.repl = repl
        self.code = code
        self.timeout = timeout
        self.out = b''

    def _run(self):
        self.out = sr.run(self.repl, self.code, timeout=self.timeout)

    @property
    def raised(self):
        """True if the device printed a traceback."""
        return b'Traceback' in self.out

    def text(self):
        return self.out.decode(errors="replace")

    def interrupt(self):
        """Write-only Ctrl-C. Safe from the scheduler thread: never reads."""
        sr.interrupt(self.repl)

    def finish(self, timeout=None):
        """Ctrl-C, then join. Returns True if the thread ended."""
        self.interrupt()
        return self.join(self.timeout + 5 if timeout is None else timeout)

    @staticmethod
    def once(repl, code, timeout=5):
        """Synchronous run for setup blocks. Raises on a device-side traceback."""
        out = sr.run(repl, code, timeout=timeout)
        if b'Traceback' in out:
            raise DeviceError("device-side failure:\n" + out.decode(errors="replace"))
        return out


class Listener(Worker):
    """Sole owner of port.read on the data port. Writes frames to a file."""

    def __init__(self, path:str, port:Serial, stop=None, wait=2e-3, flush=True):
        super().__init__(stop)
        self.path = path
        self.port = port
        self.wait = wait
        self.flush = flush
        
        # Unlink output, drop the marker written by vsp.find_data_port:
        self.prime()

    # In software and hardware control, "priming" means clearing out old or 
    # stale state before launching a process.
    def prime(self, unlink=True):
        """Unlink the output and drop the port's input buffer. Before start().
        
        Return the number of bytes that were in the input buffer.
        """
        if unlink:
            try:
                os.remove(self.path)
            except OSError:
                pass
        n = self.port.in_waiting
        self.port.reset_input_buffer()
        return n

    def _run(self):
        sr.read_to_file(path=self.path, port=self.port, stop=self.stop,
                        wait=self.wait, flush=self.flush)

    def size(self):
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0

    def frames(self, frame_size=FRAME_SIZE):
        return self.size() / frame_size

    def close(self, drain_s=0.0, timeout=5.0):
        """Drain, stop, join. Closes the port only if the reader actually ended.

        Returns "closed", "close failed", or "reader hung" — in the last case
        the port is deliberately left open rather than closed under a live read.
        """
        if drain_s:
            time.sleep(drain_s)
        self.stop.set()
        self.join(timeout)
        if self.is_alive():
            return "reader hung"
        try:
            self.port.close()
        except OSError:
            return "close failed"
        return "closed"


class Observer(Worker):
    """Detects breakout from the back-EMF step in the per-frame mean.
 
    While the weight is stuck, current tracks duty and the frame means lie on
    the ramp's line. At breakout the coil moves, back-EMF subtracts from the
    driving voltage, and the mean steps DOWN off that line. So: fit a line to
    the last `nfit` means, extrapolate one frame, and trigger when the new mean
    falls more than `thresh` codes below the prediction, `m` times running.
 
    Always reads the newest complete frame in the file, never a backlog, so the
    detection lag is bounded by `period` regardless of how far behind it gets.
    Frame position comes from unwrapped SEQ, so skipped frames widen the fit's
    x-spacing instead of distorting its slope.
 
    On trigger: call `on_trigger` (normally Keeper.interrupt), set `hit`, fill
    `result`, and end the thread. On `stop`, end the thread with whatever
    `result` holds. Either way `outcome` says which happened.
 
    thresh=None disables detection: the thread starts, reports "disabled", and
    returns without opening the file. `hit` then never fires, so a caller
    waiting on it simply waits out its timeout. Callers need no None-checks.
    """
 
    def __init__(self, path, thresh=None, on_trigger=None, stop=None,
                 frame_size=FRAME_SIZE, period=0.01,
                 nfit=8, m=3, warmup=0, divint=None, history=True):
        super().__init__(stop)
        self.path = path
        self.thresh = thresh            # codes below the extrapolated line
        self.on_trigger = on_trigger
        self.frame_size = frame_size
        self.period = period
        self.nfit = nfit                # means held for the fit
        self.m = m                      # consecutive breaches required
        self.warmup = warmup            # frames ignored after the first read
        self.divint = divint            # only for reporting seconds
        self.nsamp = (frame_size - HDR_LEN) // WORD_SIZE
 
        # Reported state. The scheduler may read these at any time.
        self.hit = type(self.stop)()    # threading.Event
        self.outcome = "not started"
        self.result = {}
        self.nseen = 0                  # frames actually sampled
        self.nrun = 0                   # current run of breaches
        self.idx_h = [] if history else None
        self.mean_h = [] if history else None
        self.resid_h = [] if history else None
 
    # -- reporting -------------------------------------------------------------
    def status(self):
        """A snapshot for the scheduler. Safe to call from another thread."""
        return {
            "outcome":  self.outcome,
            "hit":      self.hit.is_set(),
            "seen":     self.nseen,
            "run":      self.nrun,
            "last":     self.mean_h[-1] if self.mean_h else None,
            "result":   dict(self.result),
            "err":      self.err,
        }
 
    def _seconds(self, idx):
        if self.divint is None:
            return None
        return idx * self.nsamp * sample_period_s(self.divint)
 
    # -- detection -------------------------------------------------------------
    def _mean(self, chunk):
        w = np.frombuffer(chunk, dtype='<u2', offset=HDR_LEN, count=self.nsamp)
        return float((w & CODE_MASK).mean())
 
    def _fire(self, idx, seq, mean, pred, resid):
        self.result = {
            "idx":      int(idx),
            "seq":      int(seq),
            "mean":     mean,
            "pred":     pred,
            "resid":    resid,
            "t_s":      self._seconds(idx),
            "wall":     time.monotonic(),
            "seen":     self.nseen,
            "thresh":   self.thresh,
            "nfit":     self.nfit,
            "m":        self.m,
        }
        self.outcome = "breakout"
        try:
            if self.on_trigger is not None:
                self.on_trigger()
        except Exception as e:
            self.err = repr(e)          # the detection still stands
        finally:
            self.hit.set()
 
    def _record(self, pos, mean, resid):
        if self.idx_h is not None:
            self.idx_h.append(pos)
            self.mean_h.append(mean)
            self.resid_h.append(resid)
 
    def _run(self):
        if self.thresh is None:         # detector off: hold no file, do no work
            self.outcome = "disabled"
            return
 
        fs = self.frame_size
        xs, ys = [], []                 # the held window, x in frames
        prev_seq = None
        pos = 0                         # unwrapped frame index
        last_k = -1
 
        with open(self.path, 'rb') as f:
            # Frame phase: the file does not begin at a frame boundary.
            phase = None
            while phase is None and not self.stop.is_set():
                phase = _find_phase_f(f, fs)
                if phase is None:
                    time.sleep(self.period)
            if phase is None:
                self.outcome = "stopped before phase"
                return
 
            while not self.stop.is_set():
                end = f.seek(0, 2)
                k = (end - phase) // fs         # complete frames in the file
                if k == 0 or k == last_k:
                    time.sleep(self.period)
                    continue
                last_k = k
 
                f.seek(phase + (k - 1) * fs)    # newest complete frame only
                chunk = f.read(fs)
                if len(chunk) < fs or chunk[:MAGIC_SIZE] != MAGIC_LE:
                    time.sleep(self.period)     # torn write or lost alignment
                    continue
 
                seq = get_seq(chunk)
                if prev_seq is None:
                    pos = 0
                else:
                    d = (seq - prev_seq) & 0xFFFF
                    if d == 0:
                        time.sleep(self.period)
                        continue                # same frame; file has not grown
                    pos += d
                prev_seq = seq
 
                self.nseen += 1
                if self.nseen <= self.warmup:
                    continue
 
                mean = self._mean(chunk)
 
                # Extrapolate from the held window, then admit the new point.
                if len(xs) >= self.nfit:
                    slope, icept = np.polyfit(np.array(xs), np.array(ys), 1)
                    pred = float(slope * pos + icept)
                    resid = mean - pred
                    self._record(pos, mean, resid)
                    if resid < -self.thresh:
                        self.nrun += 1
                        if self.nrun >= self.m:
                            self._fire(pos, seq, mean, pred, resid)
                            return
                    else:
                        self.nrun = 0
                else:
                    self._record(pos, mean, None)
 
                xs.append(pos)
                ys.append(mean)
                if len(xs) > self.nfit:
                    xs.pop(0)
                    ys.pop(0)
 
        self.outcome = "stopped"