"""Type stub for MicroPython's `usb.device.core` (micropython-lib).

Hand-written; verified against core.py (MIT, Angus Gratton).
Covers only what CDCInterface inherits and what application code
touches. Descriptor and Buffer are declared opaque -- neither is
constructed outside the library.
"""

from typing import Any, Callable

def get() -> _Device:
    """Return the singleton _Device, constructing it on first call."""

def split_bmRequestType(bmRequestType: int) -> tuple[int, int, int]:
    """Split bmRequestType into (recipient, type, direction)."""

class Descriptor:
    """Descriptor-building helper. Constructed by _Device.config()."""

class Buffer:
    """Interrupt-safe single-producer/single-consumer buffer."""

class Interface:
    """Base class for a USB interface (or associated group of interfaces)."""

    def __init__(self) -> None: ...
    def desc_cfg(
        self, desc: Descriptor, itf_num: int, ep_num: int, strs: list[str | None]
    ) -> None:
        """Append this interface's configuration descriptor bytes.

        Called twice per _Device.config(): once with dummy arguments to
        size the buffer, once for real. Must be idempotent.
        Raises NotImplementedError on the base class.
        """

    def num_itfs(self) -> int:
        """Number of USB interfaces this object represents. Base: 1."""

    def num_eps(self) -> int:
        """Number of endpoint numbers this object claims. Base: 0."""

    def on_open(self) -> None:
        """Called when the host configures the device."""

    def on_reset(self) -> None:
        """Called when the host resets the device. No USB is available after."""

    def is_open(self) -> bool:
        """True between on_open() and on_reset()."""

    def on_device_control_xfer(self, stage: int, request: memoryview) -> bool | Any:
        """Non-standard device-recipient control transfer. Base returns False.

        Return True to continue, False to STALL, or a buffer to supply
        data for the transfer. `request` is only valid during the call.
        """

    def on_interface_control_xfer(self, stage: int, request: memoryview) -> bool | Any:
        """Interface-recipient control transfer. Base returns False."""

    def on_endpoint_control_xfer(self, stage: int, request: memoryview) -> bool | Any:
        """Endpoint-recipient control transfer. Base returns False."""

    def xfer_pending(self, ep_addr: int) -> bool:
        """True if a transfer is already queued on ep_addr."""

    def submit_xfer(
        self,
        ep_addr: int,
        data: bytes | bytearray | memoryview,
        done_cb: Callable[[int, int, int], None] | None = None,
    ) -> None:
        """Queue a non-control transfer.

        done_cb receives (ep_addr, result, xferred_bytes) and may be
        invoked before this call returns.
        Raises RuntimeError if not open, already pending, or on DCD error.
        """

    def stall(self, ep_addr: int, *args: bool) -> bool | None:
        """Get the endpoint STALL state, or set it with one extra argument."""

class _Device:
    """Singleton USB device. Obtain via get(), never construct directly."""

    def init(self, *itfs: Interface, **kwargs: Any) -> None:
        """active(False), config(*itfs, **kwargs), active(True).

        Re-enumerates. If a host fd is already open on this device it
        will die with OSError: [Errno 5].
        """

    def config(self, *itfs: Interface, **kwargs: Any) -> None:
        """Build and install descriptors. Raises OSError if still active.

        Keyword arguments: builtin_driver, manufacturer_str, product_str,
        serial_str, configuration_str, id_vendor, id_product, bcd_device,
        device_class, device_subclass, device_protocol, config_str,
        max_power_ma, remote_wakeup. builtin_driver takes a bool or a
        machine.USBDevice.BUILTIN_* constant.
        """

    def active(self, *optional_value: bool) -> bool:
        """Get, or with one argument set, whether the device is available.

        Active does not imply the host has enumerated it; use
        Interface.is_open() for that.
        """