"""Nuitka input for the Holix CLI binary.

The standalone build options live in ``[tool.nuitka]`` and are applied by
``scripts/nuitka/build.py``. This module only starts the existing CLI.
"""

from __future__ import annotations

from cli.main import main

if __name__ == "__main__":
    main()
