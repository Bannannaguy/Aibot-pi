#!/usr/bin/env python3
"""Backwards-compatible launcher for the Knox web server.

The application now lives in the `knox` package and starts from `main.py`.
"""

import sys
from pathlib import Path

# Add Code/ to Python's import search path so `main` can be found when this
# old launcher is started directly from any folder.
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

# Re-export main() so the old `Code/server.py` command still works.
from main import main  # noqa: E402

if __name__ == "__main__":
    main()
