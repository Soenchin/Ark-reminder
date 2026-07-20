#!/usr/bin/env python
"""快捷脚本：探测 PRTS 当前活动。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from arkreminder.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main(["probe-prts", *sys.argv[1:]]))
