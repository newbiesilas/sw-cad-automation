# -*- coding: utf-8 -*-
"""JSON 后端: 确定性消费结构化图纸 JSON(经语义校验)。

这是 AI 工作流的主入口 —— 视觉模型/人工先把图纸信息填入标准 schema,
本后端负责确定性校验与规范化, 保证下游建模不吃垃圾数据。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..errors import DrawingParseError
from ..input_validation import validate_drawing_data
from ..models import ParsedDrawing
from .base import ParserBackend


class JsonBackend(ParserBackend):
    name = "json"
    confidence = 1.0

    def parse(self, source: Any) -> ParsedDrawing:
        if source is None:
            raise DrawingParseError("json 后端缺少数据")
        if isinstance(source, (str, Path)):
            path = Path(source)
            if not path.exists():
                raise DrawingParseError(f"图纸 JSON 不存在: {path}")
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    source = json.load(fh)
            except Exception as exc:  # noqa: BLE001
                raise DrawingParseError(f"读取 {path} 失败: {exc}") from exc
        if not isinstance(source, dict):
            raise DrawingParseError("图纸 JSON 顶层必须是对象")
        drawing = validate_drawing_data(source)
        drawing.meta.setdefault("backend", self.name)
        return drawing
