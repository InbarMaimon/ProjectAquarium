"""Firmware
"""
import aquarium.controller.serial_repl as sr

MODE_TRIGGER_SELF = 0x1 << 28

repl, _ = sr.find_repl_port()
test_prompt = f"""
adc.adc_initialization(ch=0, div_int=adc.MAX_DIVINT)   # 1 kS/s, FIFO+DREQ armed
dma, buf, _ = adc.dma_initialize(buf_bits=7, seg_bits=1, trigger=False)

seg_no = 2
dma.count = {MODE_TRIGGER_SELF} | (len(buf) // adc.WORD_SIZE // seg_no)
dma.active(True)
mcn.mem32[adc.CS] |= adc.START_MANY

print("running; count =", hex(dma.count))
for _ in range(5):
    print("  write =", hex(dma.write), " count =", hex(dma.count))

print("aborting...")
dma.active(False)
print("aborted; active =", dma.active(), "  write = ", hex(dma.write), " count =", hex(dma.count))

mcn.mem32[adc.CS] &= ~adc.START_MANY
dma.close()
"""

print(sr.run(repl, test_prompt))
