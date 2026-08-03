"""
See https://www.mouser.com/datasheet/2/1081/PCap04_Datasheet-1890470.pdf
pg. 16      - timings
pg. 70-71   - opcode
pg. 73      - SPI Settings (polarity, phase)

Note: power-up takes ~4ms.

Wiring:
  VDD       → [purple]  → 3V3
  GND       → [black]   → GND
  chip detect  → #unconnected
  IIC_EN    → [gray]    → GND
  SSN_PG0   → [green]   → GP17
  MOSI_SDA  → [red]     → GP19
  SCK_SCL   → [yellow]  → GP18
  MISO_PG1  → [blue]    → GP16
  INTN_PG5  → [white]   → GP20
"""

import serial_repl as sr

# ---------------------------------------------------------------------------
# Boot banner
# ---------------------------------------------------------------------------
banner = [
    "=" * 50,
    "  Moticont GVCM-015-025-01 / 810-01 hold controller",
    "  Pico 2W  |  20 kHz PWM  |  GP0=PWM  GP1=DIR  GP2=RESET",
    "  Driver is DISABLED on boot. Send 'enable' to start.",
    "  Type 'status' for current settings.",
    "=" * 50
]


# from cdc_tests import handle_line
#
# def on():
#   sr.run(handle_line, banner)
