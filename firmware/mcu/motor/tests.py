"""Serial command interface over a motor.Motor instance.

Commands (case-insensitive):
  enable          - release RESET, driver becomes active
  disable         - assert RESET, driver disabled (coil de-energised)
  duty <0-100>    - set PWM duty cycle as a percentage
  sine [center_%] [amplitude_%] [period_ms]
  dir <0|1>       - set direction (0 = OUTB->OUTA, 1 = OUTA->OUTB)
  status          - print current duty, direction, and enable state
"""

import sys
import select
import time
import math

import comm.serial_repl as sr
import motor


# --- Command handlers ---------------------------------------------------------
def cmd_enable(mtr, _args):
    mtr.enable()
    return "Driver ENABLED  |  duty={:.2f}%  dir={}".format(mtr.duty, mtr.dir)


def cmd_disable(mtr, _args):
    mtr.disable()
    return "Driver DISABLED  (coil de-energised, RESET asserted)"


def cmd_duty(mtr, args):
    if not args:
        return "ERROR: usage:  duty <0-100>"
    try:
        val = float(args[0])
    except ValueError:
        return "ERROR: duty value must be a number"
    if not (mtr.floor <= val <= mtr.ceiling):
        return "ERROR: duty must be between {} and {}".format(mtr.floor, mtr.ceiling)
    applied = mtr.set_duty(val)
    return "Duty set to {:.2f}%  {}".format(
        applied, "(applied)" if mtr.enabled else "(staged - enable driver to apply)")


def cmd_sine(mtr, args):
    """sine [center_%] [amplitude_%] [period_ms]

    Oscillates duty as center + amplitude*sin(t). Send any character to stop.
    """
    try:
        center    = float(args[0]) if len(args) > 0 else 4.0
        amplitude = float(args[1]) if len(args) > 1 else 1.0
        period_ms = float(args[2]) if len(args) > 2 else 2000.0
    except ValueError:
        return "ERROR: usage:  sine [center_%] [amplitude_%] [period_ms]"

    if not mtr.enabled:
        return "ERROR: driver not enabled - send 'enable' first"

    peak = center + amplitude
    if peak > mtr.ceiling:
        return "ERROR: center+amplitude={:.1f}% exceeds ceiling {:.1f}%".format(
            peak, mtr.ceiling)

    print("Sine running: center={}%  amplitude={}%  period={}ms".format(
        center, amplitude, period_ms))
    print("Send any key to stop.")

    resting = mtr.duty
    step_ms = 1
    steps   = int(period_ms / step_ms)
    i       = 0
    while True:
        if sys.stdin in select.select([sys.stdin], [], [], 0)[0]:
            sys.stdin.read(1)
            break
        angle = 2 * math.pi * (i % steps) / steps
        mtr.set_duty(center + amplitude * math.sin(angle))
        time.sleep(step_ms / 1000)
        i += 1

    mtr.set_duty(resting)
    return "Sine stopped. Duty restored to {:.2f}%".format(mtr.duty)


def cmd_dir(mtr, args):
    if not args or args[0] not in ("0", "1"):
        return "ERROR: usage:  dir <0|1>"
    mtr.set_dir(int(args[0]))
    return "Direction set to {}".format(mtr.dir)


def cmd_status(mtr, _args):
    return "\n".join([
        "--- Status ---",
        "  Enabled  : {}".format(mtr.enabled),
        "  Duty     : {:.2f}%".format(mtr.duty),
        "  Ceiling  : {:.2f}%".format(mtr.ceiling),
        "  Direction: {}  (0=OUTB->OUTA  1=OUTA->OUTB)".format(mtr.dir),
        "  PWM freq : {} Hz".format(motor.gvcm.PWM_FREQ_HZ),
    ])


COMMANDS = {
    "enable":  cmd_enable,
    "disable": cmd_disable,
    "duty":    cmd_duty,
    "sine":    cmd_sine,
    "dir":     cmd_dir,
    "status":  cmd_status,
}

# --- Interface: ---------------------------------------------------------------
def make_handler(mtr):
    """Bind a Motor to a serial_repl-compatible handle_line(line)."""
    def handle_line(line):
        parts = line.strip().lower().split()
        if not parts:
            return
        name, args = parts[0], parts[1:]
        if name in COMMANDS:
            print(COMMANDS[name](mtr, args))
        else:
            print("Unknown command. Available: " + " | ".join(sorted(COMMANDS)))
    return handle_line


def on():
    """REPL interface for testing.

    Serial commands (case-insensitive):
    enable          - release RESET, driver becomes active
    disable         - assert RESET, driver disabled (coil de-energised)
    duty <0-100>    - set PWM duty cycle as a percentage  e.g. "duty 35"
    sine [center_%] [amplitude_%] [period_ms]
    dir <0|1>       - set direction  (0 = OUTB→OUTA, 1 = OUTA→OUTB)
    status          - print current duty, direction, and enable state

    Notes:
    - This is open-loop. Start with a LOW duty cycle (~10-20%) and increase
        slowly until the coil holds position against gravity. Exceeding the
        motor's continuous current rating will cause overheating.
    - GVCM-051-025-01 continuous force is modest; don't run at 100% duty
        for extended periods without checking motor temperature.
    - The RESET pin is active-LOW on the 810-01. Driving GP2 HIGH releases
        the driver; driving it LOW disables it.
    """
    banner = [
        "=" * 50,
        "  Moticont GVCM-015-025-01 / 810-01 hold controller",
        "  Pico 2W  |  20 kHz PWM  |  GP0=PWM  GP1=DIR  GP2=RESET",
        "  Driver is DISABLED on boot. Send 'enable' to start.",
        "  Type 'status' for current settings.",
        "=" * 50
    ]

    mtr = motor.Motor(
        duty = 0,
        direction = True,
        ceiling = 12,
        floor = 0.0,
        freq = 20_000)
    sr.interface(make_handler(mtr), banner)