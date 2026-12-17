# -*- coding: utf-8 -*-
"""图纸解析统一入口。

parse_drawing(request) 按 input.type 路由:
- json   确定性后端: 解析/校验结构化图纸 JSON(适合 AI 视觉步骤输出的标准 schema)
- pdf    从 PDF 提取文本与尺寸模式(低置信度)
- image  调用可插拔视觉模型(OpenAI 兼容接口)输出 schema JSON, 再做确定性校验
- auto   按扩展名选择 pdf/image, 失败时给出指引
"""
from __future__ import annotations

from typing import Any

from ..errors import DrawingParseError
from ..input_validation import validate_drawing_data
from ..models import ParsedDrawing
from . import json_backend, pdf_backend, image_backend

BACKENDS = {
    "json": json_backend.JsonBackend,
    "pdf": pdf_backend.PdfBackend,
    "image": image_backend.ImageBackend,
}


def parse_drawing(request: dict[str, Any]) -> ParsedDrawing:
    """解析图纸, 返回 ParsedDrawing。任何失败都抛 DrawingParseError。"""
    inp = request.get("input") or {}
    itype = str(inp.get("type", "auto")).lower()

    if itype == "auto":
        path = str(inp.get("path", "")).lower()
        if path.endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff")):
            itype = "image"
        elif path.endswith((".pdf",)):
            itype = "pdf"
        elif path.endswith((".json",)):
            itype = "json"
        else:
            raise DrawingParseError(
                "无法从扩展名判断图纸格式, 请显式指定 input.type",
                hints=["支持 json | pdf | image", "或先用视觉模型把图纸转成 json"],
            )

    if itype == "json":
        data = inp.get("data")
        if data is None and inp.get("path"):
            json_backend_impl = json_backend.JsonBackend()
            return json_backend_impl.parse(str(inp["path"]))
        return json_backend.JsonBackend().parse(data)

    backend_cls = BACKENDS.get(itype)
    if backend_cls is None:
        raise DrawingParseError(f"未知后端: {itype!r}")
    try:
        if itype == "image":
            cfg = inp.get("vision", {})
            if not isinstance(cfg, dict):
                raise DrawingParseError("input.vision 必须是 JSON 对象")
            return backend_cls(cfg).parse(str(inp["path"]))
        return backend_cls().parse(str(inp["path"]))
    except DrawingParseError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DrawingParseError(f"{itype} 解析失败: {exc}") from exc


__all__ = ["parse_drawing", "validate_drawing_data"]
