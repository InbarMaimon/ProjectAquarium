import time

from motor import waveforms

# --- Constants: ---------------------------------------------------------------
DT_US       = 1000      # between drive steps

# --- Classes: -----------------------------------------------------------------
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

    def push(self, waveform: waveforms.Waveform, duration):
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

# --- Functions: ---------------------------------------------------------------
def drive(mtr, tasks, dt_us=DT_US, verbose=False):
    """Play [(Waveform1, duration1), ...] in order on core 0.
    """
    try:
        while True:
            wf, T = tasks.pop()
            if wf is None:
                break
            mtr.set_wave(wave=wf, setpoint=0)
            if mtr.wave is None:
                raise RuntimeError("mtr.wave is None after set_wave")
            mtr.enable()
            t_f = time.ticks_add(time.ticks_ms(), int(T))
            while time.ticks_diff(t_f, time.ticks_ms()) > 0:
                mtr.drive()
                time.sleep_us(dt_us)
            if verbose:
                print(f"motor: task {wf.label} completed.")
    finally:
        mtr.disable()


