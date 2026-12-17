# -*- coding: utf-8 -*-
"""参数化草图构建器: 图元 + 命名驱动尺寸(可在 SW 里编辑)。

所有坐标单位为米(经 mm() 换算)。草图创建后会为关键几何添加**命名尺寸**,
如 R_OUTER / TIP_X / BORE_D 等, 满足"可编辑参数化零件"要求;
命名尺寸既可在 SolidWorks 界面里双击修改, 也可用 update_dimension() 回改。
"""
from __future__ import annotations

import math
from typing import Any, Iterator

from ..errors import BuildError
from .com_layer import mm, get_member, empty_variant


class SketchBuilder:
    """一个草图会话。"""

    def __init__(self, model: Any, plane: str = "Front Plane", *, fully_define: bool = False):
        self.fully_define = fully_define
        self.model = model
        self.plane = plane
        self.name: str | None = None
        self.sketch: Any = None
        self.dimensions: dict[str, Any] = {}
        self.dim_warnings: list[str] = []

    # ------------------------------------------------------------ 会话
    def __enter__(self) -> "SketchBuilder":
        self.model.ClearSelection2(True)
        planes = {"front": ("Front Plane", "前视基准面"),
                  "top": ("Top Plane", "上视基准面"),
                  "right": ("Right Plane", "右视基准面")}
        candidates = planes.get(self.plane.lower(), (self.plane,))
        selected = False
        for name in candidates:
            try:
                ok = self.model.Extension.SelectByID2(name, "PLANE", 0, 0, 0, False, 0,
                                                      empty_variant(), 0)
                if ok:
                    selected = True
                    break
            except Exception:  # noqa: BLE001
                continue
        if not selected:
            raise BuildError(f"找不到基准面: {self.plane}")
        self.sketch = self.model.SketchManager.InsertSketch(True)
        if self.sketch is None:
            # 部分版本返回 None 但草图已激活
            try:
                self.sketch = self.model.SketchManager.ActiveSketch
            except Exception:  # noqa: BLE001
                self.sketch = None
        if self.sketch is None:
            raise BuildError(f"无法在 {self.plane} 上新建草图")
        self.name = self._sketch_name()
        return self

    def __exit__(self, error_type, *_: Any) -> None:
        try:
            if error_type is None and self.fully_define:
                self._define_from_origin()
        finally:
            self.model.SketchManager.InsertSketch(True)
            self.model.ClearSelection2(True)

    def _define_from_origin(self) -> None:
        active = self.model.SketchManager.ActiveSketch
        if get_member(active, "GetConstrainedStatus") == 3:
            return
        self.model.ClearSelection2(True)
        origins = ("Point1@Origin", "点1@原点", "Point1@原点", "点1@Origin")
        if not any(self.model.Extension.SelectByID2(
                name, "EXTSKETCHPOINT", 0, 0, 0, False, 6, empty_variant(), 0)
                for name in origins):
            raise BuildError(f"{self.name}: 无法定位草图尺寸原点")
        # Mark 6 supplies both datum directions. Do not use fixed geometry.
        self.model.SketchManager.FullyDefineSketch(
            True, True, 1023, True, 1, empty_variant(), 1, empty_variant(), 1, 1)
        status = get_member(active, "GetConstrainedStatus")
        if status != 3:
            raise BuildError(f"{self.name}: 完全定义未通过，约束状态 {status}")

    def _sketch_name(self) -> str:
        name = get_member(self.sketch, "Name", default=None)
        if not name:
            feat = get_member(self.model, "FirstFeature")
            while feat is not None:
                if get_member(feat, "GetTypeName2", default="") == "ProfileFeature":
                    name = get_member(feat, "Name")
                feat = get_member(feat, "GetNextFeature")
        if not name:
            raise BuildError("无法识别活动草图，停止以避免选中其他草图")
        return str(name)

    # ------------------------------------------------------------ 图元
    def line(self, x1: float, y1: float, x2: float, y2: float) -> Any:
        ent = self.model.SketchManager.CreateLine(mm(x1), mm(y1), 0, mm(x2), mm(y2), 0)
        self._check(ent, "直线")
        return ent

    def arc(self, cx: float, cy: float, a1_deg: float, a2_deg: float,
            radius: float | None = None, direction: int = 1) -> Any:
        """center + 起止角度的圆弧; direction: 1=逆时针(角度增大), -1=顺时针。
        radius=None 时由 start 端点确定(单位圆); 传 radius 则使用给定半径。"""
        if radius is None:
            x1, y1 = cx + math.cos(math.radians(a1_deg)), cy + math.sin(math.radians(a1_deg))
            x2, y2 = cx + math.cos(math.radians(a2_deg)), cy + math.sin(math.radians(a2_deg))
        else:
            x1, y1 = cx + radius * math.cos(math.radians(a1_deg)), cy + radius * math.sin(math.radians(a1_deg))
            x2, y2 = cx + radius * math.cos(math.radians(a2_deg)), cy + radius * math.sin(math.radians(a2_deg))
        return self.arc_pts(cx, cy, x1, y1, x2, y2, direction)

    def arc_pts(self, cx: float, cy: float, x1: float, y1: float, x2: float, y2: float,
                direction: int = 1) -> Any:
        ent = self.model.SketchManager.CreateArc(
            mm(cx), mm(cy), 0, mm(x1), mm(y1), 0, mm(x2), mm(y2), 0, direction)
        self._check(ent, "圆弧")
        return ent

    def centered_rectangle(self, width: float, height: float) -> None:
        edges = self.model.SketchManager.CreateCenterRectangle(
            0.0, 0.0, 0.0, mm(width / 2), mm(height / 2), 0.0)
        if not edges:
            raise BuildError("中心矩形创建失败")
        for edge in edges:
            a, b = get_member(edge, "GetStartPoint2"), get_member(edge, "GetEndPoint2")
            if a is None or b is None:
                continue
            if abs(a.Y - b.Y) < 1e-10 and a.Y > 0:
                self.dimension("WIDTH", [edge], 0, height / 2 + 8)
            elif abs(a.X - b.X) < 1e-10 and a.X > 0:
                self.dimension("HEIGHT", [edge], width / 2 + 8, 0)
        if not {"WIDTH", "HEIGHT"} <= self.dimensions.keys():
            raise BuildError("中心矩形驱动尺寸创建失败")

    def circle(self, cx: float, cy: float, radius: float) -> Any:
        ent = self.model.SketchManager.CreateCircle(mm(cx), mm(cy), 0, mm(cx + radius), mm(cy), 0)
        self._check(ent, "圆")
        return ent

    # ------------------------------------------------------------ 命名尺寸
    def dimension(self, name: str, entities: list[Any], x: float, y: float,
                  kind: str = "auto") -> bool:
        """给选中的图元加驱动尺寸并命名(尽力而为: 失败返回 False 并记警告, 不中断建模)。"""
        try:
            self.model.ClearSelection2(True)
            for ent in entities:
                if not get_member(ent, "Select4", True, empty_variant()):
                    raise BuildError("尺寸图元选择失败")
            display = self.model.AddDimension2(mm(x), mm(y), 0)
            dim = get_member(display, "GetDimension2", 0)
            if dim is None:
                raise BuildError("未取得驱动尺寸")
            dim.Name = name
            self.dimensions[name] = dim
            return True
        except Exception as exc:  # noqa: BLE001
            self.dim_warnings.append(f"命名尺寸 {name} 失败: {exc}")
            return False

    def dim_radius(self, name: str, arc_ent: Any, x: float, y: float) -> bool:
        return self.dimension(name, [arc_ent], x, y, "radius")

    def dim_diameter(self, name: str, circle_ent: Any, x: float, y: float) -> bool:
        return self.dimension(name, [circle_ent], x, y, "diameter")

    def dim_distance(self, name: str, p1: tuple[float, float], p2: tuple[float, float],
                     x: float, y: float) -> bool:
        e1 = self.model.SketchManager.CreatePoint(mm(p1[0]), mm(p1[1]), 0)
        e2 = self.model.SketchManager.CreatePoint(mm(p2[0]), mm(p2[1]), 0)
        ok = self.dimension(name, [e1, e2], x, y, "linear")
        try:
            get_member(e1, "ConstructionGeometry")  # 已构造点自动隐藏
        except Exception:  # noqa: BLE001
            pass
        return ok

    # ------------------------------------------------------------ 读回
    def read_value(self, name: str, default: float | None = None) -> float | None:
        """读命名尺寸当前值(mm)。"""
        for dim_name in (f"{name}@{self.name}", name):
            try:
                param = self.model.Parameter(dim_name)
                if param is not None:
                    return float(param.SystemValue) * 1000.0
            except Exception:  # noqa: BLE001
                continue
        return default

    @staticmethod
    def _check(ent: Any, what: str) -> None:
        if ent is None:
            raise BuildError(f"草图图元创建失败: {what}")
