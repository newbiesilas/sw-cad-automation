"""Native linked model views. Validate references and outlines before saving."""
from pathlib import Path
from typing import Any

from .drawing_annotations import annotate
from ..errors import BuildError
from ..models import StageResult
from .com_layer import SwConnection, get_member, pythoncom, VARIANT


VIEW_NAMES = {
    "front": ("*Front", "*前视"), "back": ("*Back", "*后视"),
    "top": ("*Top", "*上视", "*俯视"), "bottom": ("*Bottom", "*下视"),
    "right": ("*Right", "*右视"), "left": ("*Left", "*左视"),
    "iso": ("*Isometric", "*等轴测"), "trimetric": ("*Trimetric", "*左右二等角轴测"),
}


def view_positions(names, width, height, first_angle):
    if len(set(names)) != len(names) or any(n not in VIEW_NAMES for n in names):
        raise BuildError("视图名称重复或不支持")
    x, y = width * .39, height * .65
    near, far = width * .155, width * .76
    below, above = height * .29, height * .89
    if not first_angle:
        near, far = far, near
        below, above = above, below
    positions = {"front": (x, y), "right": (near, y), "left": (far, y),
                 "top": (x, below), "bottom": (x, above),
                 "iso": (width * .755, y), "trimetric": (width * .755, y),
                 "back": (width * .755, y)}
    if not first_angle:
        positions["iso"] = positions["trimetric"] = (width * .73, height * .32)
    return {name: positions[name] for name in names}


def check_outlines(boxes, width, height):
    for i, (name, box) in enumerate(boxes.items()):
        left, bottom, right, top = box
        if not (0 < left < right < width and 0 < bottom < top < height):
            raise BuildError(f"视图 {name} 超出图纸或轮廓无效")
        for other, (a, b, c, d) in list(boxes.items())[:i]:
            if left < c and a < right and bottom < d and b < top:
                raise BuildError(f"视图 {name} 与 {other} 重叠")


class LinkedDrawing:
    def __init__(self, conn: SwConnection):
        self.conn = conn

    def create(self, part_path: str, output_dir: str, drawing_name: str,
               views: list[str] | None = None,
               scale: tuple[float, float] = (1.0, 1.0), annotations=None) -> StageResult:
        result = StageResult(stage="solidworks_linked_drawing", ok=False)
        try:
            source = Path(part_path).resolve(strict=True)
            self.conn.connect()
            model = self.conn.open_part(source)
            available = get_member(model, "GetModelViewNames") or []
            template = Path(self.conn._find_template("drawing"))
            a3 = template.with_name("gb_a3.drwdot")
            doc = self.conn.new_doc("drawing", str(a3 if a3.is_file() else template))
            sheet = get_member(doc, "GetCurrentSheet")
            props = get_member(sheet, "GetProperties2")
            width, height = props[5:7]
            layout = view_positions(views or ["front", "right", "top", "iso"],
                                    width, height, bool(props[4]))
            created: dict[str, Any] = {}
            for role, (x, y) in layout.items():
                name = next((n for n in VIEW_NAMES[role] if n in available), None)
                if not name:
                    raise BuildError(f"模型中缺少 {role} 标准方向")
                v = doc.CreateDrawViewFromModelView3(str(source), name, x, y, 0.0)
                if v is None:
                    raise BuildError(f"无法创建 {role} 视图")
                v.UseSheetScale = 0
                v.ScaleRatio = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, scale)
                v.SetDisplayMode3(False, 2 if role in ("iso", "trimetric") else 1, False, True)
                created[role] = v
            if not doc.ForceRebuild3(False):
                raise BuildError("工程图重建失败")
            boxes = {}
            for role, view in created.items():
                ref = get_member(view, "ReferencedDocument")
                if Path(get_member(ref, "GetPathName") or "").resolve() != source:
                    raise BuildError(f"{role} 视图引用错误")
                ratio = get_member(view, "ScaleRatio")
                if not ratio or abs(ratio[0] / ratio[1] - scale[0] / scale[1]) > 1e-6:
                    raise BuildError(f"{role} 比例回读不符")
                boxes[role] = list(get_member(view, "GetOutline"))
            check_outlines(boxes, width, height)
            dimensions = annotate(doc, created, annotations) if annotations else []
            doc.ViewZoomtofit2()
            base = Path(output_dir).resolve()
            drawing = base / f"{drawing_name}.slddrw"
            pdf = base / f"{drawing_name}.pdf"
            self.conn.save(doc, drawing)
            result.artifacts.update(drawing=str(drawing), views=list(created))
            self.conn.save(doc, pdf)
            if not drawing.stat().st_size or not pdf.stat().st_size:
                raise BuildError("工程图或 PDF 文件为空")
            result.artifacts["pdf"] = str(pdf)
            result.parameters_used = {"dimension_values_mm": dimensions, "outlines_m": boxes, "sheet_m": [width, height],
                                      "first_angle": bool(props[4])}
            result.ok = True
        except Exception as exc:
            result.failure_reason = f"{type(exc).__name__}: {exc}"
        return result
