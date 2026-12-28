"""EP5 1.8 offline emulator POC (Track 3, tools/ep5-emu).

This package is a self-contained, clean-room Python scaffold for offline
container loading, address-space modelling, a minimal MN103 interpreter, and
reproducible trace capture.  It does not import code from GPL-3.0 projects and
does not perform any camera or device I/O.

See README.md and PROVENANCE.md for boundaries and licence notes.
"""

__all__ = ["loader", "memory_bus", "cpu", "trace", "devices"]
__version__ = "0.1.0"
