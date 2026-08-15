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