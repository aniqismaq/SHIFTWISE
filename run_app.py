"""Local launcher script for SHIFTWISE."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    app_file = ROOT / "app.py"
    cmd = [sys.executable, "-m", "streamlit", "run", str(app_file)]
    return subprocess.call(cmd, cwd=str(ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
