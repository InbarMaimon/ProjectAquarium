"""
Sources:
- DATASHEET: https://pip-assets.raspberrypi.com/categories/1214-rp2350/documents/RP-008373-DS-2-rp2350-datasheet.pdf
- MAP: https://www.raspberrypi.com/documentation/pico-sdk/hardware.html
"""

import sys, time, gc
import array
import rp2

import machine as mcn

# ---- constants: --------------------------------------------------
# calibration
V_REF   = 3.31      # volts: the Pico source voltage

# pins
PIN_ADC_A = 26
PIN_ADC_B = 27
PIN_ADC_C = 28

# time
ADC_FS_SRC  = 48e6      # Clock frequency required by the ADC.
ADC_NCYCL   = 96        # Number of clock cycles it takes to complete and ADC.
MAX_DIVINT  = 47_999    # Gives 1 kS/s
# memory addresses
ADC_BASE = 0x400A0000   # See DATASHEET, p. 32
DREQ_ADC = 48           # See MAP
CS, RES, FCS, FIFO, DIV = ADC_BASE, ADC_BASE+0x04, ADC_BASE+0x08, ADC_BASE+0x0C, ADC_BASE+0x10
# bits
START_MANY  = 1 << 3    # CS
ADC_READY   = 1 << 8
CS_ERR_STICKY = 1 << 10
FCS_UNDER     = 1 << 10 # FCS
FCS_OVER      = 1 << 11
FIFO_EN     = 1         # FIFO
DREQ_EN     = 1 << 3
FIFO_EMPTY  = 1 << 8
THRESH_1    = 1 << 24
# CDC buffer depth
CDC_BUF_LEN = 256       # All-or-nothing

# config
ADC_BUF_LEN = 32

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

def _cleanup(dma, ch:int=0):

    # Shut dma down:
    if dma.active(): dma.active(False)

    # Clean registers:
    fcs = mcn.mem32[FCS]                        # read BEFORE disabling
    cs  = mcn.mem32[CS]
    if fcs & FCS_UNDER:
        print("FCS.UNDER - read from empty FIFO")
    if cs & CS_ERR_STICKY:
        print("CS.ERR_STICKY - at least one bad conversion")
    mcn.mem32[FCS]  = FCS_OVER | FCS_UNDER      # 1 clears WC; EN=0 disables FIFO
    mcn.mem32[CS]   = 1 | ch << 12 | CS_ERR_STICKY

    # Close dma:
    dma.close()

    return

def dma_initialize(ch:int=0, div_int:int=0):
    if 0 < div_int < 96:
        print("div_int 1..95 has no effect; use 0 or >=96\n")

    # Config:
    buf = array.array('H', bytearray(2*ADC_BUF_LEN))
    mcn.ADC(mcn.Pin(26 + ch))                   # Pick pin (channel)
    mcn.mem32[CS]  = 1 | ch << 12  
    while not mcn.mem32[CS] & ADC_READY: pass   # READY
    mcn.mem32[DIV] = div_int << 8               # Sampling rate as fraction of max rate
    mcn.mem32[FCS] = FIFO_EN | DREQ_EN | THRESH_1   # FIFO EN, DREQ EN, THRESH=1
    while not mcn.mem32[FCS] & FIFO_EMPTY:      # drain to EMPTY
        mcn.mem32[FIFO]

    # DMA setup:
    dma = rp2.DMA()
    dma.config(read=FIFO, write=buf, count=ADC_BUF_LEN, trigger=True,
                ctrl=dma.pack_ctrl(size=1, inc_read=False, inc_write=True,
                                treq_sel=DREQ_ADC))

    return dma, buf

def dma_timing(ch:int=0, div_int=0):
    dma, _ = dma_initialize(ch=ch, div_int=div_int)
    mcn.mem32[CS] |= START_MANY
    timeout_us = 1_000_000      # 1s timeout
    t0 = time.ticks_us()
    over = False
    while dma.active() and time.ticks_diff(time.ticks_us(), t0) < timeout_us:
        if mcn.mem32[FCS] & FCS_OVER:
            over = True
    if dma.active():
        _cleanup(dma, ch)
        return None
    if over:
        print("FCS.OVER - FIFO overflowed; DMA fell behind, samples LOST.\n")
        _cleanup(dma, ch)
        return None
    fs = ADC_BUF_LEN / (time.ticks_diff(time.ticks_us(), t0) * 1e-6)
    print("fs = ", fs)
    _cleanup(dma, ch)
    gc.collect()
    return fs

def read_voltage_test(ch:int = 0, div_int=MAX_DIVINT):
    # 'h' = signed 16-bit int or 'H' = unsigned 16-bit int
    if not 0 <= ch <= 2:
        raise ValueError

    dma, buf = dma_initialize(ch=ch, div_int=div_int)

    SAFETY_FACTOR = 10
    t_smpl  = max(ADC_NCYCL, div_int+1) / ADC_FS_SRC
    timeout_ms = SAFETY_FACTOR * 1000 * ADC_BUF_LEN * t_smpl
    
    mcn.mem32[CS] |= START_MANY                 # initiate reading
    t0 = time.ticks_ms()
    over = False
    while dma.active() and time.ticks_diff(time.ticks_ms(), t0) < timeout_ms:
        if mcn.mem32[FCS] & FCS_OVER:
            over = True
    if dma.active():
        _cleanup(dma, ch)
        raise RuntimeError("DMA timeout — check DREQ_ADC / ADC_BASE")
    if over:
        print("FCS.OVER - FIFO overflowed; DMA fell behind, samples LOST.\n")
        _cleanup(dma, ch)
        raise RuntimeError("FIFO overflow — samples lost")
    _cleanup(dma, ch)
    
    sys.stdout.buffer.write(buf)


# --- Pico testing -------------------------------------------------------------
def time_copy():
    dma, buf = dma_initialize()
    for i in range(ADC_BUF_LEN):
        buf[i] = i  

    t0 = time.time_us()
    cdc.write(buf)
    print("writing time = ", time.time_us() - t0)