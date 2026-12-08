# -*- coding: utf-8 -*-
"""PDF 后端: 提取文本并按尺寸/公差模式做启发式解析。

说明: 扫描图/照片型 PDF(公式、轮廓多为图片)只能得到低置信度的尺寸线索,
建议先用视觉模型转 json 再走 json 后端。本后端输出 confidence<1 的结果,
由参数映射阶段负责列出缺失参数。
"""
from __future__ import annotations

import re
from typing import Any

from ..errors import DrawingParseError
from ..models import ParsedDrawing, Dimension, TitleBlock, DrawingView

from .base import ParserBackend

_DIM_PATTERNS = [
    # Ø16H7 / Ø5H7 通孔配作
    re.compile(r"[Ø⌀]?\s*(?P<d>\d+(?:\.\d+)?)\s*(?P<tol>H\d+|h\d+|JS\d+|M\d+|G\d+)?"),
    # R54 / R 10
    re.compile(r"(?<![A-Za-z])R\s*(?P<r>\d+(?:\.\d+)?)"),
    # 22° / 135°
    re.compile(r"(?P<a>\d+(?:\.\d+)?)\s*°"),
    # 0.025 公差值 / +0.018 / -0.012
    re.compile(r"(?P<s>[+-])\s*(?P<t>\d+(?:\.\d+)?)"),
]
_LINEAR = re.compile(r"(?<![A-Za-z0-9])(?P<v>\d+(?:\.\d+)?)(?![A-Za-z0-9°])")


class PdfBackend(ParserBackend):
    name = "pdf"
    confidence = 0.4

    def parse(self, source: Any) -> ParsedDrawing:
        path = str(source)
        text = self._extract_text(path)
        if not text.strip():
            raise DrawingParseError(
                f"PDF 无可提取文本: {path}",
                hints=["扫描图 PDF 请走 image 后端(视觉模型)",
                       "或手动/用视觉模型整理成 json 后走 json 后端"],
            )
        drawing = ParsedDrawing(units="mm", confidence=self.confidence)
        drawing.meta["backend"] = self.name
        drawing.views.append(DrawingView(name="main", projection="front",
                                         notes="PDF 文本反求, 视图结构未知"))
        # 尺寸线索
        for i, line in enumerate(text.splitlines()):
            line = line.strip()
            for m in _DIM_PATTERNS[0].finditer(line):
                val = float(m.group("d"))
                drawing.dimensions.append(Dimension(
                    name=f"dim_{i}_{m.start()}",
                    kind="diameter" if ("Ø" in line or "⌀" in line) else "linear",
                    value=val,
                    tol_upper=0.0 if m.group("tol") else None,
                    tol_lower=None,
                    text=line,
                ))
                if m.group("tol"):
                    drawing.dimensions[-1].tol_upper = None
                    drawing.dimensions[-1].meta["hole_tolerance"] = m.group("tol")
                    drawing.dimensions[-1].text = f"Ø{val}{m.group('tol')}"
            for m in _DIM_PATTERNS[1].finditer(line):
                drawing.dimensions.append(Dimension(
                    name=f"r_{i}_{m.start()}", kind="radius",
                    value=float(m.group("r")), text=line,
                ))
            for m in _DIM_PATTERNS[2].finditer(line):
                drawing.dimensions.append(Dimension(
                    name=f"ang_{i}_{m.start()}", kind="angle",
                    value=float(m.group("a")), text=line,
                ))
        drawing.warnings.append(
            "PDF 文本解析为低置信度启发式结果; 建议提供结构化 json 图纸以获得完整参数"
        )
        return drawing

    @staticmethod
    def _extract_text(path: str) -> str:
        try:
            import fitz  # PyMuPDF
        except ImportError:
            try:
                from pypdf import PdfReader
            except ImportError:
                raise DrawingParseError(
                    "PDF 解析需要 pymupdf 或 pypdf, 请 pip install pymupdf",
                    hints=["pip install cad-ai-automation[pdf]"],
                ) from None
            reader = PdfReader(path)
            return "\n".join((page.extract_text() or "") for page in reader.pages)
        doc = fitz.open(path)
        try:
            return "\n".join(page.get_text() for page in doc)
        finally:
            doc.close()
