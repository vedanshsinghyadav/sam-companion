"""Enable running SAM via `python -m sam`."""

from __future__ import annotations

from sam.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
