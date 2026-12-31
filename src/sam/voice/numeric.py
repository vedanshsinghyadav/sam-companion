"""Load numpy without the memory it would reserve for calculations that SAM never does.

Its OpenBLAS library starts one thread per processor core and reserves over 700 MB for them.
Only large matrix calculations use those, and the speech engines bring their own.
"""

from __future__ import annotations

import os
import sys
import threading

_SETTING = "OPENBLAS_NUM_THREADS"
_lock = threading.Lock()


def load_numpy() -> None:
    """Import numpy with one OpenBLAS thread. Does nothing if it is loaded or not installed."""
    with _lock:
        if "numpy" in sys.modules or _SETTING in os.environ:
            return
        os.environ[_SETTING] = "1"
        try:
            import numpy  # noqa: F401
        except ImportError:
            pass  # The engine that needs it reports this.
        finally:
            # Programs that SAM starts, such as an editor, must not inherit it.
            os.environ.pop(_SETTING, None)
