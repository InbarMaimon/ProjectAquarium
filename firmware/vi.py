"""
Sources:
- DATASHEET: https://pip-assets.raspberrypi.com/categories/1214-rp2350/documents/RP-008373-DS-2-rp2350-datasheet.pdf
- MAP: https://www.raspberrypi.com/documentation/pico-sdk/hardware.html
"""

import sys, time, gc
import array

import rp2
import machine as mcn

from firmware import adc

# ---- Constants: --------------------------------------------------
# calibration
V_REF   = 3.31      # volts: the Pico source voltage

# config
TX_BUF_LEN = 32

# --- Hot config ---------------------------------------------------------------
adc_26 = mcn.ADC(mcn.Pin(26))    # GP26 / ADC0
adc_27 = mcn.ADC(mcn.Pin(27))    # GP27 / ADC1


def digitizer(signal):
    return 19750*signal + 173

# ------------------------------------------------------------------------------
def read_pin(adc):
    return adc.read_u16()

def read_loop(adc, n=10000, k=1):
    av_av = 0
    sp_av = 0
    sd_av = 0
    for _ in range(k):
        l = []
        for _ in range(n):
            l.append(adc.read_u16())
        av = sum(l)/n
        sp = max(l) - min(l)
        sd = 0
        av_av += av
        sp_av += sp
        sd_av += sd
        for i in range(n):
            sd += l[i]**2
        sd = (sd/n - av**2)**0.5
        print(f"average = {av}\nspan = {sp}\nstandard deviation = {sd}")
        print(f"100 last results = {l[-100:] if n >=100 else l}")
    if k > 1:
        av_av /= k
        sp_av /= k
        sd_av /= k
        print(f"average = {av_av}\nspan = {sp_av}\nstandard deviation = {sd_av}")

# ------------------------------------------------------------------------------
def read_avg(adc, k=512):
    acc = 0
    for _ in range(k):
        acc += adc.read_u16()
    return (acc / k) * V_REF / 65535   # volts at the ADC pin

def read_avg_mv(adc, k=512):
    return int(read_avg(adc, k=512) * 1000)

# def read_diff(adc_a, adc_b):
#     va = read_avg(adc_a) / DIV_A       # volts at shunt terminal A
#     vb = read_avg(adc_b) / DIV_B       # volts at shunt terminal B
#     return (va - vb) / R_SENSE         # amps, signed

def print_voltage(k = 1):
    while True:
        v = read_avg(adc_26, k=k)
        print(f"V = {v*1000:8.2f} mV")
        time.sleep(0.2)

def read_voltage_test(ch:int = 0, div_int=adc.MAX_DIVINT):

    if not 0 <= ch <= 2:
        raise ValueError

    dma, buf = adc.dma_initialize(buf_size=TX_BUF_LEN, trigger=True)

    SAFETY_FACTOR = 10
    t_smpl  = max(adc.ADC_NCYCL, div_int+1) / adc.ADC_FS_SRC
    timeout_ms = SAFETY_FACTOR * 1000 * TX_BUF_LEN * t_smpl
    
    mcn.mem32[adc.CS] |= adc.START_MANY                 # initiate reading
    t0 = time.ticks_ms()
    over = False
    while dma.active() and time.ticks_diff(time.ticks_ms(), t0) < timeout_ms:
        if mcn.mem32[adc.FCS] & adc.FCS_OVER:
            over = True
    if dma.active():
        adc._cleanup(dma, ch)
        raise RuntimeError("DMA timeout — check DREQ_ADC / ADC_BASE")
    if over:
        print("FCS.OVER - FIFO overflowed; DMA fell behind, samples LOST.\n")
        adc._cleanup(dma, ch)
        raise RuntimeError("FIFO overflow — samples lost")
    adc._cleanup(dma, ch)
    
    sys.stdout.buffer.write(buf)


# --- Pico testing -------------------------------------------------------------
def time_copy():
    dma, buf = dma_initialize()
    for i in range(TX_BUF_LEN):
        buf[i] = i  

    t0 = time.time_us()
    cdc.write(buf)
    print("writing time = ", time.time_us() - t0)