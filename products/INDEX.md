# products/ — index

`products/` is untracked except this file, `orders/`, and the `.md`/`.txt`
notes. This index lists the formal documents kept locally and where each came
from.

```
products/
├── orders/                                         (tracked)
│   ├── purchase-order_motor.PDF
│   ├── receipt_motor-GVCM-051-025-01_driver-810-01.pdf
│   ├── receipt_motor-GVCM-051-025-01_driver-810-01_revision.pdf
│   ├── receipt_PCap04EVAKIT V2.0.pdf
│   ├── receipts_cables_generator-lrs-100-24_raspberry-pi-pico.pdf
│   └── receipt_solderstuff_cables.pdf
├── GVCM_051_025_01/
│   ├── gvcm-051-025-01.pdf                         [1]
│   └── NB-174E-Engineering_Information.pdf         [2]
├── PCAP04-Development-Kit/
│   ├── datasheet.pdf                               [3]
│   ├── user-guide.pdf                              [3]
│   └── ref_main.c                                  [4]
└── raspberry_pi_pico_2w/
    ├── RP-008304-DS-3-pico-2-w-datasheet.pdf       [5]
    ├── RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf [6]
    ├── RP-008373-DS-2-rp2350-datasheet.pdf         [7]
    ├── micropython-docs.pdf                        [8]
    ├── RP2350.svd                                  [9]
    └── raspberry-pi-pico2-rp2350-pinout-diagram.png [10]
```

## Sources

1. Moticont GVCM-051-025-01 voice-coil motor datasheet. — TODO: link
2. NB-174E engineering information. — TODO: link
3. ScioSense PCap04 datasheet (SC-001050-DS) and PCap04-EVA-KIT V2.0 user guide
   (SC-001587-UG): <https://www.sciosense.com/pcap04-capacitance-to-digital-converter/#downloads>
4. ScioSense PCap04 sample code, `PCap04_Sample_Code/Core/Src/main.c`, renamed.
   Source of `STANDARD_FW` (548 B) and `standard_cfg_bytewise` (52 B) and of the
   bring-up sequence used in `firmware/mcu/cdc/pcap.py`. Its config differs from
   the datasheet in places (e.g. CFG26 `0x50` vs mandatory `0x52`):
   <https://github.com/sciosense/pcap04-sample-code/blob/main/PCap04_Sample_Code/Core/Src/main.c>
5. Raspberry Pi Pico 2 W datasheet (latest revision):
   <https://datasheets.raspberrypi.com/picow/pico-2-w-datasheet.pdf>
6. Raspberry Pi Pico-series Python SDK (latest revision):
   <https://datasheets.raspberrypi.com/pico/raspberry-pi-pico-python-sdk.pdf>
7. RP2350 datasheet (latest revision):
   <https://datasheets.raspberrypi.com/rp2350/rp2350-datasheet.pdf>
8. MicroPython documentation, PDF build:
   <https://docs.micropython.org/en/latest/micropython-docs.pdf>
9. RP2350 SVD, pico-sdk `src/rp2350/hardware_regs/RP2350.svd`; input to
   `aquarium/tools/svd2consts.py`:
   <https://github.com/raspberrypi/pico-sdk/blob/master/src/rp2350/hardware_regs/RP2350.svd>
10. Pico 2 pinout diagram. — TODO: link
