# -*- coding: utf-8 -*-
"""SolidWorks 多视图联动工程图: 视图直接引用零件模型(原生关联)。

模型参数修改 + 重建后, 工程图视图随之更新 —— "多视图联动画图"。
支持 front / top / right / left / isometric 视图与 1:1 比例, 输出 .slddrw 与 PDF。
"""
from __future__ import annotations

import os
from typing import Any

from ..errors import BuildError
from ..models import DesignPlan, StageResult
from .com_layer import SwConnection, mm

VIEW_NAMES = {
    "front": "*Front", "back": "*Back", "top": "*Top", "bottom": "*Bottom",
    "right": "*Right", "left": "*Left", "iso": "*Isometric", "trimetric": "*Trimetric",
}


class LinkedDrawing:
    """把零件出成关联多视图工程图。"""

    def __init__(self, conn: SwConnection):
        self.conn = conn
        self.sheet_width_m = 0.420
        self.sheet_height_m = 0.297

    def create(self, part_path: str, output_dir: str, drawing_name: str,
               views: list[str] | None = None,
               scale: tuple[float, float] = (1.0, 1.0)) -> StageResult:
        result = StageResult(stage="solidworks_linked_drawing", ok=False)
        views = views or ["front", "right", "top", "iso"]
        try:
            self.conn.connect()
            doc = self.conn.new_doc("drawing")
            # 布局: 2x2 网格
            positions = [(0.05, 0.16), (0.24, 0.16), (0.05, 0.05), (0.24, 0.05)]
            made = 0
            for name, (x, y) in zip(views, positions):
                vname = VIEW_NAMES.get(name)
                if vname is None:
                    continue
                try:
                    view = doc.CreateDrawViewFromModelView3(
                        os.path.abspath(part_path), vname, x, y, 0)
                except Exception:  # noqa: BLE001
                    view = None
                if view is None:
                    result.warnings.append(f"视图 {name} 创建失败")
                    continue
                try:
                    view.ScaleRatio = scale
                except Exception:  # noqa: BLE001
                    pass
                made += 1
            if made == 0:
                raise BuildError("所有视图创建失败")
            doc.ForceRebuild3(False)
            dwg_path = os.path.join(output_dir, f"{drawing_name}.slddrw")
            self.conn.save(doc, dwg_path)
            result.artifacts["drawing"] = dwg_path
            result.artifacts["views"] = views[:made]
            pdf_path = os.path.join(output_dir, f"{drawing_name}.pdf")
            try:
                if doc.SaveAs3(pdf_path, 0, 3):
                    result.artifacts["pdf"] = pdf_path
            except Exception:  # noqa: BLE001
                result.warnings.append("PDF 导出失败")
            result.ok = True
        except BuildError as exc:
            result.failure_reason = str(exc)
        except Exception as exc:  # noqa: BLE001
            result.failure_reason = f"{type(exc).__name__}: {exc}"
        return result
