# -*- coding: utf-8 -*-
"""使 tests 无需安装即可导入 src/cadai。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
