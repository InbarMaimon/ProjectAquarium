"""CDC export in the secondary thread (core 1).

Core 1 runs Pcap.export_loop(duration_ms) unchanged and touches nothing else.
Core 0 drives the motor and must not touch the Pcap until Export.join() returns:
for the duration of the run, core 1 owns SPI0, SSN and the data port.

Cross-core state: Export.done and Export.err, written by core 1 only.
Nothing about the motor crosses cores.

Ctrl-C reaches core 0 only. It stops the motor (disable in finally); the export
on core 1 runs out its duration and then calls bringdown() itself.

    from motor import multithreading as mt
    p = pcap.get(); p.bringup()
    mt.session(p, mtr, [(wfm.hold(20), 2000), (wfm.sine(20, 5, 500), 5000)])
"""
import time
import _thread

class Sensor:
    """Pcap.export_loop on core 1 for a fixed duration."""

    def __init__(self, so):
        self.so     = so    # Sensor object
        self.reports= []    
        self.done   = True  # core 1 writes, after start()
        self.err    = None  # core 1 writes, after start()
    
    def _run(self, duration):
        try:
            self.so.export_loop(duration)
        except Exception as e:
            self.err = e
        finally:
            self.done = True

    def report(self, msg=None):
        if msg is None:
            return self.reports
        else:
            self.reports.append(msg)

    def start(self, duration, override=None):
        self.so.bringup(override=override)
        if not self.done:
            raise RuntimeError("export already running")
        self.err  = None
        self.done = False
        try:
            _thread.start_new_thread(self._run, (duration,))
        except OSError as e:
            self.done = True
            raise RuntimeError("core 1 busy.") from e
        return self

    def join(self, timeout):
        WAIT_SHORT = 100
        t0 = time.ticks_ms()
        while not self.done:
            time.sleep_ms(10)
            if time.ticks_diff(time.ticks_ms(), t0) > timeout:
                self.so.abort = True
                while not self.done:
                    if time.ticks_diff(time.ticks_ms(), t0) > WAIT_SHORT:
                        raise RuntimeError(f"core 1 export did not finish after manual aborting.")
                    time.sleep_ms(10)              
                self.report(f"core 1 export did not finish at timeout: {timeout}ms. Manually aborted.")
        time.sleep_ms(50)   # done is set just before the thread returns
        if self.err is not None:
            raise self.err
        return True
