## 1. The device tree

```
boot.py ──── link.py
main.py ──── adc.py ──── link.py
        ├─── motor.py
        ├─── motor_interface.py ── motor.py, motor_tests.py, serial_repl.py (device)
        ├─── motor_tests.py ────── motor.py
        └─── cdc_tests.py
```

| device | host mirror | kept in step by hand |
|---|---|---|
| `adc.py` constants | `pico2w/adc_consts.py` | pins, register offsets, bit masks, `MAGIC`, `HDR_LEN`, `FCLK`, `ADC_NCYCL`, `WORD_SIZE` |
| `link.py` constants | `pico2w/link_consts.py` | `TXBUF_DEFAULT`, `TXBUF_PATH` |

`TXBUF_DEFAULT` additionally has a third copy on the device filesystem, in
`txbuf.cfg`, which is what `link.setup()` actually reads. All three must agree
or the host's `FRAME_SIZE` is wrong and every frame fails to align.

Note also the name collision: `serial_repl.py` is also the name of a host-side 
module.

### `boot.py` and `main.py`

By default, MicroPython runs `boot.py` and then `main.py` at every reset, hard or soft, and at no other time — which is why loading new modules onto the device has no effect until you reset it.

`boot.py` calls `link.setup()`, building the second CDC interface that carries the sample stream; this reconfigures USB and re-enumerates the device, so any host handle that is open across a reset goes stale. `link.setup()` must run before anything imports `adc`, which reads `link.txbuf_size` at import time.
`main.py` only imports the modules a session needs, so that they are bound at the REPL and in host-sent paste blocks; it defines nothing and starts nothing.

Note that an unhandled exception in `boot.py` does **not** halt the device:
MicroPython prints the traceback and proceeds to `main.py` and the REPL. A
failed `setup()` therefore leaves a board that looks alive and has no data
interface.

## 2. motor

Raspberry Pi Pico 2W  →  Moticont 810-01 driver  →  GVCM-015-025-01

### Wiring
  GP0  → [brown/violet] → 810-01 PWM pin
  GP1  → [orange] → 810-01 DIR pin
  GP2  → [white] → 810-01 RESET pin  (active LOW: pull low to disable driver)
  GND  → [black/gray] → 810-01 Logic GND

### Specifications
PWM frequency : 20 kHz  (inaudible, well within driver 50 kHz max)
Control       : USB serial (115200 baud) — connect with any terminal
                e.g.  screen /dev/ttyACM0 115200
                      PuTTY, Thonny REPL, etc.

