# -*- coding: utf-8 -*-
"""解析后端基类。"""
from __future__ import annotations

from typing import Any

from ..models import ParsedDrawing


class ParserBackend:
    """解析后端协议。子类实现 parse()。"""

    name = "base"
    confidence = 0.5

    def parse(self, source: Any) -> ParsedDrawing:
        raise NotImplementedError
