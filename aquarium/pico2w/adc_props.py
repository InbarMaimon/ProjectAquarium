"""Functions expressing properties of the pico's ADC.
"""
import numpy as np

from .adc_consts import FCLK, ADC_NCYCL

# --- Constants ----------------------------------------------------------------
ADC_BITS  = 12
ADC_MAX   = (1 << ADC_BITS) - 1         # 4095
CODE_MASK = 0x0FFF                      # bits 11:0 = conversion result
ERR_BIT   = 1 << 15                     # FCS.ERR_EN per-conversion error flag
VREF_DEF  = 3.3                         # ADC_VREF pin, volts

# --- Functions ----------------------------------------------------------------
def dtoa(values):
    """Digital to analog value."""
    offset = 173
    codes = np.asarray(values, dtype=np.int64) & CODE_MASK
    return ((codes - offset) / ADC_MAX).astype(np.float64)

def sample_period_s(divint):
    """Seconds per conversion. The 96-cycle floor dominates below divint=96."""
    return max(ADC_NCYCL, divint + 1) / FCLK
