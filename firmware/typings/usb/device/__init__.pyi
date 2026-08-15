"""Type stub for MicroPython's `usb.device` package (micropython-lib).

Mirrors __init__.py: only `get` is re-exported. Everything else lives
in usb.device.core and must be imported from there.
"""

from . import core as core
from .core import get as get