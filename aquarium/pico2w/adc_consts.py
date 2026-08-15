"""Should correspond exactly to the consts in the firmware adc.py module.
Include all constants that are not derived from another module (e.g. link.py).
"""

# pins
PIN_ADC_A = 26
PIN_ADC_B = 27
PIN_ADC_C = 28

# TRANS_COUNT MODE field (RP2350 only)
MODE_NORMAL       = 0x0 << 28
MODE_TRIGGER_SELF = 0x1 << 28
COUNT_MASK        = 0x0FFFFFFF

# time
ADC_FS_SRC  = 48e6      # Clock frequency required by the ADC.
ADC_NCYCL   = 96        # Number of clock cycles it takes to complete and ADC.
MAX_DIVINT  = 47_999    # Gives 1 kS/s
FAST_DIVINT = 191       # Gives 250 kS/s
# memory addresses
ADC_BASE = 0x400A0000   # See DATASHEET, p. 32
DREQ_ADC = 48           # See MAP
CS, RES, FCS, FIFO, DIV = ADC_BASE, ADC_BASE+0x04, ADC_BASE+0x08, ADC_BASE+0x0C, ADC_BASE+0x10
# bits
START_ONCE  = 1 << 2    # CS
START_MANY  = 1 << 3
ADC_READY   = 1 << 8
CS_ERR      = 1 << 9
CS_ERR_STICKY   = 1 << 10
FIFO_EN         = 1     # FCS
FCS_ERR_EN      = 1 << 2
DREQ_EN         = 1 << 3
FIFO_EMPTY      = 1 << 8
FCS_UNDER       = 1 << 10
FCS_UNDER_CLR   = 1 << 10
FCS_OVER        = 1 << 11
FCS_OVER_CLR    = 1 << 11
THRESH_1        = 1 << 24
FIFO_ERR    = 1 << 15   # FIFO

# architecture
WORD_SIZE   = 2
FCLK        = 48_000_000    # cycle/sec; nominal clock frequency of the pico 2.

# Integrity & security
MAGIC           = 0xA55A
HDR_LEN         = 12
