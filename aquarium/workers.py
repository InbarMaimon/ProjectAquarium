from asyncio import Queue
from sympy.testing.runtests import TimeOutError
import os
import time
import struct
import numpy as np
from pathlib import Path
from serial import Serial
import threading, queue

from . import config as cfg
from . import logger
from .pico2w import serial_repl as sr

# --- constants: ---------------------------------------------------------------
DELAY_LONG_S    = 5     # s
DELAY_SHORT_S   = 2e-1  # s
DELAY_LISTEN_MS = 5e-1  # ms. Should be less than the amount of time it takes 
                        # for a buffer to fill up.
CLOSE_THREAD    = None

DATA_DN         = "data"
DATA_T          = "data_times"

# --- Globals: -----------------------------------------------------------------
kp_cnt = 0

# --- Helpers: -----------------------------------------------------------------
def update_kp_cnt():
    global kp_cnt
    kp_cnt += 1
    return kp_cnt


# --- Classes: -----------------------------------------------------------------
class DeviceError(RuntimeError):
    """A traceback came back from the device."""

class Worker():

    def __init__(self, stop=None, log_dir=None, debug_mode=False, label=None):
        self.stop = stop if stop is not None else threading.Event()
        self.label = label if label is not None else ""
        self.thread = None
        self.out = b''
        self.err = None     # Last error in the worker's code.

        # Set log
        self.log = self.set_log(ldir=log_dir, debug_mode=debug_mode)

    @staticmethod
    def set_log(ldir=None, fn=None, debug_mode=False):
        if ldir is None:
            ldir = Path(cfg.SB_LOG_PATH)
        if fn is None:
            log = logger.log(ldir, debug_mode=debug_mode)
        else:
            log = logger.log(ldir, log_fn=fn, debug_mode=debug_mode)

        return log

    def _run(self):
        """Every subclass should implement its own _run method. 
        """
        raise NotImplementedError

    def _guard(self):
        try:
            self._run()
        except Exception as e:
            self.err = repr(e)

    def start(self):
        if self.is_alive:
            self.log.warning(f"Thread {type(self).__name__}:{self.label} already started.")
        else:
            self.thread = threading.Thread(target=self._guard, daemon=True)
            self.thread.start()
            self.log.info(f"Thread {type(self).__name__}:{self.label} started.")
        return self.thread

    
    def close_thread(self, timeout_s=None):
        """Freeze state of the worker, doesn't change anything.
        """
        closed =  self.join(DELAY_LONG_S if timeout_s is None else timeout_s)
        if closed:
            self.log.info(f"Thread {self.label} terminated.")
        else:
            self.log.warning(f"Thread {self.label} failed to terminate.")
        return closed

    @property
    def is_alive(self):
            # If the thread doesn't exist, return False without checking its state.
            return self.thread is not None and self.thread.is_alive()


    def join(self, timeout_s=None):
        """
        Caller stops and waits for the thread to reach the end of its target
        function natural completion. If timeout reached, caller is freed with 
        the thread still running.
        """
        if self.thread is not None:
            self.thread.join(timeout_s)   # Pause execution of the calling thread 
                                        # until self.thread completes or the
                                        # timeout expires.
        if not self.is_alive:
            self.thread = None
        return not self.is_alive

class Commander(Worker):
    """The commander: runs a code block on the MCU and owns the MCU error 
    channel.

    Blocks on the REPL port in serial_repl.run. Sole reader of that port.

    A MCU-side traceback is not a host exception. The MCU prints it and returns
    to the prompt, so sr.run returns normally and the traceback is in the captured
    bytes. Every check for that lives here.
    """
    
    def __init__(self,
        repl:Serial, init_code:str|list|None=None, stop=None,
        log_dir=None, mclog_fn=None, debug_mode=False, label="commander",
        verbose=False
        ):
        """
        Args:
            repl:       usb port object.
            init_code:  command to run on the device at initialization.
            stop:       see Worker.
            log_dir:    see Worker.
            mclog_fn:   file name for the logging of the MCU output.
            debug_mode: see Worker. Def. False
            label:      see Worker. Def. "commander".
            verbose:    if True, give reports of state automatically.
        """
        super().__init__(
            stop=stop, log_dir=log_dir, debug_mode=debug_mode, label=label
            )
        self.label  = label
        self.live = bytearray()
        self.verbose= verbose

        self.repl   = repl

        self._jobs  = queue.Queue()
        self.cc     = None   # Current command
        self.out    = b''
        self.err    = None

        self.mclog  = self.set_log(ldir=log_dir, fn=mclog_fn)

        self.start()        # Open thread
        if self.verbose:
            msg = f"thread =\t{self.thread}"
            print(msg)
            self.log.info(msg)

        if init_code is not None:       # Run init command
            self.cmd(init_code)

    # --- Report: --------------------------------------------------------------
    def get_state(self):
        return {
            "curr cmd": self.cc,
            "jobs": self._jobs.queue,
            "repl open": self.repl.is_open,
            "stopped": self.stop.is_set(),
            "out": self.out,
            "erred": self.err,
            "raised": self.raised,
            }

    def report_state(self):
        rep = (
            f"{self.label}'s state:"
            "\n\tcurrent cmd:\n", self.cc,
            "\n\tjobs:\n\t", list(self._jobs.queue),
            "\n\trepl open: ", self.repl.is_open,
            "\n\tstopped:   ", self.stop.is_set(),
            "\n\tout:       ", self.out.decode(),
            "\n\terred:     ", self.err,
            "\n\traised:    ", self.raised,
        )
        
        if self.verbose:
            print(*rep)
        return rep
    
    def report_live(self):
        out = bytes(self.live).decode()
        if self.verbose:
            print(out)
        return out

    def output(self):
        # replace corrupt bytes with he official Unicode replacement character.
        return self.out.decode(errors='replace')


    @property
    def raised(self):
        """True if the device printed a traceback."""
        return b'Traceback' in self.out


    def clear_state(self):
        self.cc = None
        self._jobs.queue.clear()
        self.stop.clear()
        self.live = bytearray()
        self.out = b''
        self.err = None

    # --- Run: -----------------------------------------------------------------
    # Secondary thread's target function:
    def _run(self):
        """A Commander runs code blocks from queue.
        Ignited by self.start() only.
        """
        while not self.stop.is_set():
            try:
                job = self._jobs.get(timeout=DELAY_SHORT_S)
            except queue.Empty:             # Wait until a job arrives
                continue
            if job is CLOSE_THREAD:         # Shutdown sentinel
                self.stop.set()
                return

            # Job arrived, perform:
            code, timeout_s, done = job
            if self.verbose:
                msg = f"timeout = {timeout_s}"
                print(msg)
                self.log.info(msg)

            self.cc = code
            self.out = b''
            self.err = None
            try:
                self.live = bytearray()
                self.out = sr.run(self.repl, code, timeout_s=timeout_s, buf=self.live)
                self.err = None
            except Exception as e:
                self.out = b''
                self.err = repr(e)
                self.log.error(f"serial_repl.run() erred with exception {e}.")
                self.stop.set()
            done.set()

            if self.raised:
                self.log.error(f"MCU raised:\n{self.output()}")
                self.stop.set()

            if self.verbose:
                msg = self.out.decode().rstrip("\n")
                print(
                    f"\n-- {self.label}.out: -----------------------------------\n",
                    msg
                    )
                self.log.info(msg)
                

            self.cc = None
        
        return

    # Main thread's command counter ledge:
    def cmd(self, code:str|list, timeout_s:float|int|None=DELAY_LONG_S, wait_timeout_s=None):
        f"""Place a command in queue.
        If queue is full, halt current command, freeze command stream.

        Parameters:
            code:           A string or list of strings that will be transferred
                to the MCU's REPL interface.
            timeout:        Command-specific max time to wait for the command to 
                finish before raising TimeoutError. If None, wait {DELAY_LONG_S}
                seconds.
                Default: None
            wait_timeout:   If a real number, wait this time in seconds for
                command to finish before returning, practically forcing the
                queue to empty. If None, wait forever. For any other value,
                don't wait.
                Note: since the command is run in a different thread, by intent 
                one should not use this option when delegating free rolling
                commands.
                Default: None.
        """
        # Check that command is of a right type:
        if not isinstance(code, (str, list)):
            self.log.error(f"code given to Commander.cmd is {code} with type " 
                           f"{type(code)}. Should be either str or list.")
            raise ValueError("Command must be str or list.")

        # Check that secondary thread exists:
        if not self.is_alive:
            self.log.warning(f"{self.label} not started.")
            return False

        # Board command in queue:
        done = threading.Event()    # job terminated, either successfully or insuccessfully.
        job = (code, timeout_s, done)
        try:
            self._jobs.put(job, block=False)
        except queue.Full as e:
            self.err = e

            self.log.error(f"{self.label}'s queue is full. Freezing commands stream...")
            self.interrupt()
            if not self.close_thread():
                raise RuntimeError("Failed to interrupt MCU-side process.")
            return done.is_set()

        # Wait for command to finish
        if isinstance(wait_timeout_s, float) or wait_timeout_s is None:
            # Wait until done
            if (not done.wait(wait_timeout_s)):
                self.log.warning(f"{code} has not returned yet.")

        if self.err:
            raise RuntimeError(self.err)
        if self.raised:
            raise RuntimeError(self.raised)

        return done.is_set()

    def send(self, line:str):
        """Answers an input() request on core 0.

        Returns the number of bytes transferred.
        """
        return self.repl.write(line.encode() + b'\r')
        
    # --- Shutdown: ------------------------------------------------------------
    
    def interrupt(self):
        """Write-only Ctrl-C."""
        sr.interrupt(self.repl)
        time.sleep(DELAY_SHORT_S)

    def _drain(self):
        """Discard pending jobs.
        Report lost commands.
        """
        removed = []
        while True:
            try:
                job = self._jobs.get_nowait()   # Drain jobs from queue
                if job is not CLOSE_THREAD:
                    _, _, done = job
                    done.set() 
            except queue.Empty:
                return removed
            removed.append(job)


    def finish(self, timeout_s=DELAY_LONG_S, thread_timeout_s=DELAY_LONG_S):
        if not self.is_alive:
            self.log.warning(f"Attempted to finish commander {self.label} with no "
                          "active thread.")
            return True
        try:
            self._jobs.put(CLOSE_THREAD, block=False)
        except queue.Full as e:
            self.err = e
            self.interrupt()    # Shutdown device-side process
            self.log.error(f"{self.label}'s queue is full. Freezing commands stream...")
            if not self.close_thread(timeout_s=thread_timeout_s):
                raise RuntimeError("Failed to interrupt device-side process.")

        now = time.time()
        while not self.stop.is_set():
            time.sleep(DELAY_SHORT_S)
            if time.time() - now > timeout_s:
                self.log.error(f"Command queue didn't empty after {timeout_s}"
                               "seconds. Killing...")
                self.kill(thread_timeout_s=thread_timeout_s)

        thread_closed = self.close_thread(timeout_s=thread_timeout_s)
        if thread_closed:
            self.thread = None
            self.stop.clear()
        return thread_closed


    def kill(self, thread_timeout_s=None):
        """Ctrl-C, then join. Returns True if the thread ended."""
        self.log.warning("Killing...")
        self._drain()       # 1. Make sure no new commands are loaded to the MCU.
        self.interrupt()    # 2. Stop current MCU-side process.
        self.stop.set()     # 3. Turn on shutdown flag - instigates closing of 
                            # the secondary thread.
        thread_closed = self.close_thread(thread_timeout_s)
                            # 4. Verify that the secondary thread is closed.
        if not thread_closed:
            self.log.error("While attempting a kill, the secondary thread didn't "
                           "terminate after sending an interrupt and setting the "
                           "stop flag. Status:\n"
                           f"{self.get_state()}\nRaising...")
            raise RuntimeError("Failed to kill secondary thread.")
        self.thread = None
        self.stop.clear()
        return


class Listener(Worker):
    """The Listener.
    When active, 
    """
    def __init__(self, 
        input:Serial, output_dir:str=cfg.SB_DATA_PATH, wait=DELAY_LISTEN_MS, flush=True,
        stop=None, log_dir=None, debug_mode=False, label=None, verbose=False
        ):
        """Writes frames to a file. Sole owner of port.read on the data port.
        """
        super().__init__(
            stop=stop, log_dir=log_dir, debug_mode=debug_mode, label=label
            )
        self.dport  = input
        self.dpath  = os.path.join(output_dir, DATA_DN)
        self.tpath  = os.path.join(output_dir, DATA_T)
        self.wait   = wait
        self.flush  = flush

        self.verbose = verbose

        # Unlink output, drop the marker written by vsp.find_data_port:
        self.prime()

    def set_opaths(self, odir):
        """Reset output paths for the listener.
        """
        if self.is_alive:
            raise RuntimeError("listener running: close() before changing output paths")
        
        os.makedirs(odir, exist_ok=True)
        
        self.dpath = os.path.join(odir, DATA_DN)
        self.tpath = os.path.join(odir, DATA_T)

        self.prime()

    # In software and hardware control, "priming" means clearing out old or 
    # stale state before launching a process.
    def prime(self, unlink=True):
        """Unlink the output and drop the port's input buffer. Before start().
        
        Return no. of lost bytes: the number of bytes that were in the input 
        buffer.
        """
        # Remove existing file
        if unlink:
            try:
                os.remove(self.dpath)
            except OSError:
                pass

        # Clear state
        self.stop.clear()
        if self.verbose:
            msg = f"self.stop.is_set() = {self.stop.is_set()}"
            print(msg)
            self.log.info(msg)
        if not self.dport.is_open:
            self.dport.open()
        n = self.dport.in_waiting
        self.dport.reset_input_buffer()
        return n

    _IDX = struct.Struct('<qq')  # (byte_offset, t_monotonic_ns)

    def _run(self):
        _IDX = struct.Struct('<qq')  # (byte_offset, t_monotonic_ns)
        with open(self.dpath, 'wb') as f, open(self.tpath, 'wb') as ft:
            tw0, t0 = time.time_ns(), time.monotonic_ns()   # wall-clock anchor
            ft.write(struct.pack('<qq', tw0, t0))
            while not self.stop.is_set():
                sr.read_to_file(file=f, port=self.dport, wait_ms=self.wait, flush=self.flush)
                t = time.monotonic_ns() - t0
                ft.write(_IDX.pack(f.tell(), t))
                if self.flush:
                    ft.flush()

    def read(self):
        """Capture contents: raw data bytes plus the arrival index.

        Returns:
            data:   uint8 array, the bytes of dpath.
            t:      ns since capture start, one per index record.
            bos:    byte offset into data at each t.
            wall0:  wall-clock ns at capture start.
        """
        idx = np.fromfile(self.tpath, dtype='<i8')
        idx = idx[:idx.size // 2 * 2].reshape(-1, 2)   # drop a partial record
        wall0, _ = idx[0]
        bos, t = idx[1:, 0], idx[1:, 1]
        data = np.fromfile(self.dpath, dtype=np.uint8)
        return {'data': data, 't': t, 'wall0': wall0, 'bos': bos}

    def size(self):
        try:
            return os.path.getsize(self.dpath)
        except OSError:
            return 0


    def close(self, drain_ms=0.0, timeout_s=DELAY_LONG_S):
        """Drain, stop, join. Closes the port only if the reader actually ended.

        Returns "closed", "close failed", or "reader hung" — in the last case
        the port is deliberately left open rather than closed under a live read.
        """
        if drain_ms:
            time.sleep(drain_ms / 10**3)
        self.stop.set()
        self.join(timeout_s)
        if self.is_alive:
            self.log.error("reader hung")
            return False
        try:
            self.dport.close()
        except OSError:
            self.log.error("close failed")
            return False
        return True