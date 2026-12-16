"""Type stub for MicroPython's `usb.device.cdc` (micropython-lib).

Hand-written; `usb.device` is mip-installed and not covered by
micropython-rp2-stubs. Verified against cdc.py and core.py
(MIT, Martin Fischer / Angus Gratton).

The real CDCInterface also inherits io.IOBase, which is not modelled
here; passing an instance where a typed stream is expected will not
check.
"""

from typing import Callable

from .core import Descriptor, Interface

class CDCInterface(Interface):
    """USB CDC serial device, resembling machine.UART.

    Presents as one Interface Association Descriptor holding a control
    interface and a data interface.
    """

    # --- Host-initiated event callbacks -------------------------------
    break_cb: Callable[[int], None] | None
    """Called with wValue when the host sends a break condition."""
    line_state_cb: Callable[[int], None] | None
    """Called with the DTR/RTS bitmask when the host changes line state."""
    line_coding_cb: Callable[[bytearray], None] | None
    """Called with the 7-byte line coding buffer when the host sets it."""

    # --- Construction / configuration ---------------------------------
    def __init__(
        self,
        *,
        baudrate: int = 9600,
        bits: int = 8,
        parity: str = "N",
        stop: int | float | str = 1,
        timeout: int = 1000,
        txbuf: int = 256,
        rxbuf: int = 256,
        flow: int = 0,
    ) -> None:
        """Construct and immediately call init() with these arguments."""

    def init(
        self,
        baudrate: int = 9600,
        bits: int = 8,
        parity: str = "N",
        stop: int | float | str = 1,
        timeout: int = 1000,
        txbuf: int = 256,
        rxbuf: int = 256,
        flow: int = 0,
    ) -> None:
        """Configure the port.

        baudrate/bits/parity/stop only set the line coding reported to
        the host; they do not affect device behaviour.

        parity is one of "N", "O", "E", "M", "S".
        stop is 1, 1.5 or 2 (matched via str(), so "1.5" also works).

        timeout is in milliseconds and bounds both read() and write().
        timeout=0 makes write() return after its first partial write.

        Raises NotImplementedError if flow != 0.
        Raises ValueError if txbuf is falsy or rxbuf < 64.
        """

    # --- Line state / line coding (read-only) --------------------------
    @property
    def rts(self) -> bool: ...
    @property
    def dtr(self) -> bool: ...
    @property
    def baudrate(self) -> int: ...
    @property
    def stop_bits(self) -> str:
        """One of "1", "1.5", "2"."""

    @property
    def parity(self) -> str:
        """One of "N", "O", "E", "M", "S"."""

    @property
    def data_bits(self) -> int: ...

    # --- Callback registration -----------------------------------------
    def set_break_cb(self, cb: Callable[[int], None] | None) -> None: ...
    def set_line_state_cb(self, cb: Callable[[int], None] | None) -> None: ...
    def set_line_coding_cb(self, cb: Callable[[bytearray], None] | None) -> None: ...

    # --- Stream I/O ------------------------------------------------------
    def write(self, buf: bytes | bytearray | memoryview) -> int:
        """Queue buf for transmission; return the number of bytes buffered.

        NOT all-or-nothing. On timeout the return value is
        len(buf) - len(remaining), i.e. a short count. Callers must
        advance a memoryview by the returned count and re-call until the
        buffer is exhausted.
        """

    def read(self, size: int) -> bytearray | None:
        """Read up to size bytes, or whatever is ready if size < 0.

        size has no default; read() with no argument is a TypeError.
        Returns None -- not b"" -- if nothing was read before timeout.
        """

    def readinto(self, b: bytearray | memoryview) -> int | None:
        """Read into b. Returns bytes read, or None if that is zero."""

    def flush(self) -> None:
        """Block until the TX buffer is drained to the USB layer.

        Raises OSError on timeout or if the interface is not open.
        """

    def ioctl(self, req: int, arg: int) -> int:
        """Stream ioctl. Supports MP_STREAM_POLL (3) and MP_STREAM_FLUSH (1)."""

    # --- Overrides called by usb.device internals; not for application code
    def desc_cfg(
        self, desc: Descriptor, itf_num: int, ep_num: int, strs: list[str | None]
    ) -> None: ...
    def num_itfs(self) -> int: ...
    def num_eps(self) -> int: ...
    def on_open(self) -> None: ...
    def on_interface_control_xfer(self, stage: int, request: memoryview) -> bool | bytearray: ...