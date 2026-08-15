"""Run procedures: keeper, listener, observers, scheduler.
"""
import os
import threading
import time
 
from serial import Serial
 
from aquarium.pico2w import serial_repl as sr
from aquarium.pico2w import vsp
from aquarium.pico2w.adc_consts import ADC_NCYCL, FAST_DIVINT, FCLK, WORD_SIZE
from aquarium.pico2w.motor_consts import SHUTDOWN_DDU, SHUTDOWN_DT

from .frames import FRAME_SIZE, HDR_LEN, PAYLOAD_BLEN, PAYLOAD_SIZE
from .workers import Keeper, Listener, Observer

# --- Constants ----------------------------------------------------------------
SEG_NO  = 2

REENUM_WAIT = 1.0       # USB re-enumeration after a hard reset
 
# --- Helpers ------------------------------------------------------------------
def frame_timing(divint):
    """(conversion period, frame production interval) in seconds.
    See RP2350 datasheet, p. 1071.
    """
    conv_time_s = max(ADC_NCYCL, divint + 1) / FCLK
    return conv_time_s, (PAYLOAD_SIZE / WORD_SIZE) * conv_time_s
 
def keeper_timeout(run_s, ceiling, disable, startup=5.0, margin=1.0,
                   ddu=SHUTDOWN_DDU, dt=SHUTDOWN_DT):
    """Bound on how long the loop prompt can legitimately take.
 
    graceful_shutdown costs ceiling/ddu * dt seconds and runs inside the
    keeper's window when disable is set — 8s from 8% at the defaults.
    """
    return startup + run_s + (ceiling / ddu * dt if disable else 0.0) + margin

# --- Tests --------------------------------------------------------------------
def ramp_test(
    output: str,
    run_s=10.0,         # secs before ctrl+C is passed to the MCU.
    keeper_tout=None,   # secs the keeper waits for the MCU; derived if None.
    ceiling=8.0,        # Duty maxed at 8%.
    seg_blen=1,         # 2^seg_bits = number of PAYLOAD-sized segments in the
                        # MCU RAM.
    divint=FAST_DIVINT, # ADC conversion rate = 2*48e6/max(divint+1, 96) B/s.
    wait_time=2e-3,     # Listener poll interval while the port buffer is empty.
    disable=False,
    step=0.02, period_ms=50,
    thresh=None,        # Observer trigger, in codes. None = no detector.
    nfit=8, m=3, obs_period=0.01,
    verbose=False
    ):
    """Ramp the coil while streaming, stop when the motor's moving part breaks 
    out of staticity (where it is held by static friction) or at run_s.
    
    Utilizes 4 threads:
        scheduler:  main (this) thread, which handles the whole procedure.
        keeper:     owns writing to the MCU via the `repl` port.
        listener:   owns reading from the MCU via the `data` port.
        observer:   reads continuously the end of the file that listener writes 
        to, and looks for a motor breakout event.

    Returns a dict whose "cause" field says why the run ended. That distinction
    is load-bearing: a breakout duty may only be recorded when cause ==
    "breakout", since an elapsed run and a detected run send the same \\x03 and
    look identical in the keeper's captured bytes.
    """
    # Derived quantities. Rates are never passed in twice.
    buf_blen = PAYLOAD_BLEN + seg_blen
    frame_size = HDR_LEN + PAYLOAD_SIZE
    if frame_size != FRAME_SIZE:
        raise ValueError(f"frame_size {frame_size} != FRAME_LEN {FRAME_SIZE}")
    conv_time_s, fill_time_s = frame_timing(divint)
    first_tout = max(5.0, 3 * fill_time_s)      # bound on reaching the loop
    if keeper_tout is None:
        keeper_tout = keeper_timeout(run_s, ceiling, disable, startup=first_tout)
 
    # Hard reset. Clears peripheral state a soft reset does not.
    repl, _ = sr.find_repl_port()
    sr.send(repl, "import machine; machine.reset()")
    try:
        repl.close()
    except OSError:
        pass
    sr.wait_for_repl(REENUM_WAIT)
 
    vsp_dict = vsp.get_vsp()
    repl: Serial = vsp_dict["repl"]
    data: Serial = vsp_dict["data"]
    if verbose:
        print("repl:", vsp_dict["r_path"], " data:", vsp_dict["d_path"])
 
    print("---\Ramp test starts.")
 
    # Device-side setup. Raises DeviceError on a device traceback.
    Keeper.once(repl, [
        "import adc",
        f"adc.adc_initialization(ch=0, div_int={divint})",
        f"dma, buf, buf_address = adc.dma_initialize("
        f"buf_bits={buf_blen}, seg_bits={seg_blen}, trigger=False)",
    ])
 
    # Workers. One stop Event serves the Listener and the Observer.
    stop = threading.Event()
    listener = Listener(output, data, stop=stop, wait=wait_time, flush=True)
 
    loop_prompt = [
        "import motor",
        "from motor_tests import cmd_status as status",
        f"mtr = motor.Motor(duty=0, ceiling={ceiling})",
        "mtr.enable()",
        "print(status(mtr, None))",
        f"ramp = motor.Ramp(mtr, step={step}, period_ms={period_ms})",
        f"adc.ping_pong_loop(dma, buf, segments=2**{seg_blen}, op=ramp)",
    ]
    if verbose:
        loop_prompt.append("print(status(mtr, None))")
    if disable:
        loop_prompt.append("mtr.disable()")
    keeper = Keeper(repl, loop_prompt, timeout=keeper_tout)

    observer = Observer(output, thresh, on_trigger=keeper.interrupt,
                        stop=stop, period=obs_period, nfit=nfit, m=m,
                        divint=divint)
    cause = "not started"
    t0 = time.monotonic()
    try:
        listener.prime()        # Drop the marker written by vsp.find_data_port.
        listener.start()
        keeper.start()
 
        # Wait for the first frame; its arrival dates loop entry.
        while True:
            if listener.size() >= FRAME_SIZE:
                print(f"Loop started at t = {time.monotonic() - t0}.")
                break
            if time.monotonic() - t0 > first_tout:
                cause = "no first frame"
                keeper.finish(timeout=5)    # join before reading .out
                raise TimeoutError(
                    f"no frame within {first_tout:.1f}s; device never entered "
                    f"the loop\n" + keeper.text())
            time.sleep(1e-3)

            # The file exists now, so the Observer can open it.
            observer.start()
 
        # Whichever comes first: a breakout, or run_s.
        remaining = run_s - fill_time_s
        if remaining <= 0:
            print(f"Pre-loop time was greater than run_s = {run_s}.")
            remaining = 0.0
        if observer.hit.wait(remaining):
            cause = "breakout"          # the Observer already sent \x03
        else:
            cause = "elapsed"
            sr.interrupt(repl)          # harmless if the Observer beat us to it
 
        if not keeper.join(keeper_tout + 5):
            cause = "keeper hung"
    finally:
        print(f"Loop ended at t = {time.monotonic() - t0}.")
 
        # Let the Listener write out the device ring and the tty buffer, then
        # stop it. Closing the port is guarded on the reader having ended.
        closed = listener.close(drain_s=2 * fill_time_s)
        observer.join(timeout=1.0)
 
        try:
            if disable:
                sr.run(repl, "mtr.graceful_shutdown()")
                if verbose:
                    keeper.out += sr.run(repl, "print(status(mtr, None))")
            repl.close()
        except OSError:
            pass
 
    if keeper.raised:
        cause = "device raised"
 
    return {
        "cause":    cause,
        "err":      keeper.err,
        "repl":     keeper.out,
        "raised":   keeper.raised,
        "bytes":    listener.size(),
        "frames":   listener.frames(),
        "listener": closed,
        "breakout": dict(observer.result),
        "observer": observer.status(),
        "divint":   divint,
        "dt":       conv_time_s,
        "ramp":     {"step": step, "period_ms": period_ms, "ceiling": ceiling},
    }
 


# Main test
def friction_profiling(output:str, wait_time=5e-4, verbose=False, buf_bits=PAYLOAD_BLEN+1):
    """
    Intended structure:
    1. Open a VSP.
    2. Initiate a DMA, unactivated.
    3. Set a host-side read-to-file loop.       # Consider the rates.
    4. Activate DMA for a predesignated duration.
    5. Decode file.
    6. Apply DAC function, save to data structure.
    7. Save to file and plot.
    """
    seg_bits = 1    # 2 = 2^1 segments, 64 bytes per segment
    frame_size = HDR_LEN + (1 << (buf_bits - seg_bits))

    # Open a VSP
    repl, _ = sr.find_repl_port()
    
    sr.send(repl, sr.CTRL_D_STR)
    try:
        repl.close()
    except OSError:
        pass
    vsp_dict = vsp.get_vsp()
    repl: Serial = vsp_dict["repl"]
    if verbose:
        print(f"repl connected at port {vsp_dict["r_path"]}")
    data: Serial = vsp_dict["data"]
    if verbose:
        print(f"data connected at port {vsp_dict["d_path"]}")

    # Initiate a DMA, unactivated
    init_out = sr.run(repl, code=[
        "import adc",
        "adc.adc_initialization(ch=0, div_int=adc.FAST_DIVINT)",
        f"dma, buf, buf_address = adc.dma_initialize(buf_bits={buf_bits}, seg_bits={seg_bits}, trigger=False)"
    ])
    if b'Traceback' in init_out:
        raise RuntimeError("device-side failure during initialisation:\n"
                           + init_out.decode(errors="replace"))
    
    # Initiate host-side read loop
    stop = threading.Event()
    def rtf():
        return sr.read_to_file(path=output, port=data, stop=stop, wait=wait_time)
    t = threading.Thread(target=rtf, daemon=True)
    t.start()

    loop_prompt = [
        "import motor",
        "mtr = motor.Motor(duty=0)",
        "mtr.enable()",
        "ramp = motor.Ramp(mtr)",
        f"adc.ping_pong_loop(dma, buf, segments=2**{seg_bits}, ramp)"
    ]
    
    sr.run(repl, loop_prompt)
    sr.run(repl, "usb_data.close()")
    
    # stop.set()
    # sr.drain(data, stop)
    t.join()
    data.close()
    repl.close()
    
