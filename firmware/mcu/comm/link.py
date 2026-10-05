"""
Transport layer: CDCInterface on the data endpoint.

Measured throughput (write length == txbuf in every case):
txbuf   | rate
-------- --------
    1036    ~508 kB/s
    2060    ~638 kB/s
    4108    ~733 kB/s
    8204    ~795 kB/s
Full-speed USB bulk caps at 1.216 MB/s; 8204 is 65% of the bus.

Two hard rules:
  - Every write call's length must equal txbuf exactly. txbuf+8 costs ~30%,
    txbuf-8 collapses to ~119 kB/s. Empirical; no mechanism established.
  - txbuf must be 2^k + HDR_LEN (1036, 2060, 4108, 8204). Other values fail a
    fixed-length slice assignment in the emit path.
Value of txbuf in host-side adc_consts.py must match.

init(timeout=0) makes write partial-capable on every call, so callers must use
an offset-advancing drain loop. flush() raises OSError -110 under timeout=0.

txbuf is a boot-time config read (txbuf.cfg); setup() takes no txbuf argument
because every call site invokes it bare after boot has built the instance.
Changing it requires rewriting txbuf.cfg and a reset.

Notes:
- here CDC = Communications Device Class.
"""
from . import config as cfg
import usb.device
from usb.device.cdc import CDCInterface

usb_data: "CDCInterface | None" = None
txbuf_size: "int | None" = None

def setup() -> "CDCInterface":
    global usb_data, txbuf_size
    if usb_data is None:
        txbuf_size = cfg.get_txbuf()    # get transfer buffer size.

        usb_data = CDCInterface()   # create a new comm object.

        usb_data.init(              # set it up.
            timeout=0,          # non-blocking I/O: when the code attempts to
                                # read or write data, it will return immediately
                                # with whatever bytes are ready rather than 
                                # pausing execution to wait for a connected host PC.
            txbuf=txbuf_size
            )
        
        usb.device.get().init(
            usb_data,
            builtin_driver=True # Delegate the handling the USB communication
                                # protocol to the internal C-level native driver
                                # of the pico.
            )
        
    return usb_data