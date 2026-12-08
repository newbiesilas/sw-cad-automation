# -*- coding: utf-8 -*-
"""AutoCAD 出图: 由 DesignPlan 生成多视图 2D 图(带尺寸/公差/孔位)。

视图与 SolidWorks 零件共享同一 DesignPlan(单一数据源) —— 参数改了以后,
重新运行即得到联动更新的 DWG; SolidWorks 工程图则直接关联模型(见 solidworks/drawing_link.py)。
"""
from __future__ import annotations

import math
from typing import Any

from ..errors import BuildError
from ..models import DesignPlan, StageResult
from .acad import AutoCADSession

_LAYERS = {
    "outline": (7, "Continuous"),      # 轮廓
    "hidden": (8, "Dashed"),           # 虚线
    "center": (1, "Center"),           # 中心线
    "dim": (3, "Continuous"),          # 尺寸
    "note": (4, "Continuous"),         # 文字
}

_VIEW_ORIGINS = {"front": (0.0, 0.0), "top": (0.0, 260.0), "right": (260.0, 0.0)}


class AutoCADDrawer:
    """把设计计划画成 2D 工程图。"""

    def __init__(self, session: AutoCADSession):
        self.s = session
        self.entities = 0

    def draw(self, plan: DesignPlan, output_path: str,
             views: list[str] | None = None) -> StageResult:
        result = StageResult(stage="autocad_drawing", ok=False)
        views = views or ["front", "top"]
        try:
            self.s.connect()
            self.s.new_document()
            for name, (color, ltype) in _LAYERS.items():
                self.s.create_layer(name, color, ltype)
            for v in views:
                self._draw_view(plan, v)
            self.s.regen()
            result.artifacts["drawing"] = self.s.save_as(output_path)
            result.ok = True
            result.parameters_used = dict(plan.parameters)
            result.validation.checks.append({
                "name": "entity_count", "value": self.entities, "ok": self.entities > 0,
            })
        except BuildError as exc:
            result.failure_reason = str(exc)
        except Exception as exc:  # noqa: BLE001
            result.failure_reason = f"{type(exc).__name__}: {exc}"
        return result

    # ---------------------------------------------------------------- 视图
    def _draw_view(self, plan: DesignPlan, view: str) -> None:
        ox, oy = _VIEW_ORIGINS.get(view, (0.0, 0.0))
        self.s.add_text(f"{view.upper()} VIEW", (ox, oy + 215), height=5, layer="note")
        if view == "front":
            self._front_view(plan, ox, oy)
        elif view == "top":
            self._top_view(plan, ox, oy)
        elif view == "right":
            self._right_view(plan, ox, oy)
        self._dimensions(plan, view, ox, oy)

    def _front_view(self, plan: DesignPlan, ox: float, oy: float) -> None:
        """主视图: XY 平面轮廓 + 凸台/孔圆。"""
        for spec in plan.feature_tree:
            if spec.kind in ("plate", "annular_sector", "extrude"):
                sk = dict(spec.sketch or {})
                if spec.kind == "annular_sector":
                    sk = {"kind": "annular_sector", **spec.params}
                self._outline(sk, ox, oy)
            elif spec.kind == "boss":
                p = spec.params
                pos = p.get("position", [0, 0])
                self.s.add_circle((ox + pos[0], oy + pos[1]), float(p["diameter"]) / 2,
                                  layer="outline")
            elif spec.kind == "hole":
                p = spec.params
                if p.get("axis", "z") == "z":
                    pos = p["position"]
                    self.s.add_circle((ox + pos[0], oy + pos[1]), float(p["diameter"]) / 2,
                                      layer="center")
                    self._hole_dim(p, ox, oy)

    def _top_view(self, plan: DesignPlan, ox: float, oy: float) -> None:
        """俯视图: 各拉伸高度带 + 通孔虚线。"""
        heights = sorted({float(s.params.get("height", 0)) for s in plan.feature_tree
                          if s.kind in ("plate", "annular_sector", "extrude", "boss", "cutout")})
        for spec in plan.feature_tree:
            if spec.kind == "annular_sector":
                p = spec.params
                c = p.get("center", [0, 0])
                self.s.add_arc((ox + c[0], oy + c[1]), float(p["outer_r"]),
                               float(p["start_deg"]) if "start_deg" in p else
                               math.degrees(math.acos((p.get("tip_x", 0) - c[0]) / p["outer_r"])),
                               float(p["end_deg"]), layer="outline")
                self.s.add_arc((ox + c[0], oy + c[1]), float(p["inner_r"]),
                               -float(p["end_deg"]), float(p["end_deg"]), layer="outline")
            elif spec.kind == "boss":
                p = spec.params
                pos = p.get("position", [0, 0])
                d = float(p["diameter"])
                self.s.add_rect(ox + pos[0] - d / 2, oy + pos[1] - float(p["height"]),
                                d, float(p["height"]), layer="hidden")

    def _right_view(self, plan: DesignPlan, ox: float, oy: float) -> None:
        max_h = float(plan.parameters.get("max_height", 0))
        env = plan.parameters.get("envelope_xy")
        if env:
            w = env["x"][1] - env["x"][0]
            self.s.add_polyline([(ox + env["x"][0], oy + 0), (ox + env["x"][1], oy + 0),
                                 (ox + env["x"][1], oy + max_h), (ox + env["x"][0], oy + max_h)],
                                closed=True, layer="outline")

    # ---------------------------------------------------------------- 细节
    def _outline(self, sk: dict[str, Any], ox: float, oy: float) -> None:
        kind = sk.get("kind")
        if kind == "polygon":
            pts = [(ox + p[0], oy + p[1]) for p in sk["points"]]
            self.s.add_polyline(pts, closed=True, layer="outline")
        elif kind == "annular_sector":
            c = sk.get("center", [0, 0])
            cx, cy = ox + c[0], oy + c[1]
            r_out, r_in = float(sk["outer_r"]), float(sk["inner_r"])
            a2 = float(sk["end_deg"])
            tip_x = sk.get("tip_x")
            a1o = math.degrees(math.acos((tip_x - c[0]) / r_out)) if tip_x is not None else float(sk["start_deg"])
            a1i = math.degrees(math.acos((tip_x - c[0]) / r_in)) if tip_x is not None else float(sk["start_deg"])
            self.s.add_arc((cx, cy), r_out, a2, a1o, layer="outline")
            self.s.add_arc((cx, cy), r_in, -a1i, a1i, layer="outline")
            self.s.add_line((cx + r_out * math.cos(math.radians(a2)), cy + r_out * math.sin(math.radians(a2))),
                            (cx + r_in * math.cos(math.radians(a2)), cy + r_in * math.sin(math.radians(a2))),
                            layer="outline")
            if tip_x is not None:
                self.s.add_line((tip_x + ox, cy + r_in * math.sin(math.radians(a1i))),
                                (tip_x + ox, cy + r_out * math.sin(math.radians(a1o))),
                                layer="outline")
        elif kind == "rect":
            o = sk.get("origin", [0, 0])
            self.s.add_polyline([(ox + o[0], oy + o[1]),
                                 (ox + o[0] + sk["width"], oy + o[1]),
                                 (ox + o[0] + sk["width"], oy + o[1] + sk["height"]),
                                 (ox + o[0], oy + o[1] + sk["height"])], closed=True, layer="outline")
        elif kind == "circle":
            c = sk.get("center", [0, 0])
            self.s.add_circle((ox + c[0], oy + c[1]), float(sk["diameter"]) / 2, layer="outline")
        self.entities += 1

    def _hole_dim(self, p: dict[str, Any], ox: float, oy: float) -> None:
        pos = p["position"]
        text = f"Ø{p['diameter']:g}"
        if p.get("thread"):
            text = f"{p['thread']}"
        if p.get("tolerance"):
            text += p["tolerance"]
        self.s.add_dim_diametric((ox + pos[0] - p["diameter"] / 2, oy + pos[1]),
                                 (ox + pos[0] + p["diameter"] / 2, oy + pos[1]),
                                 p["diameter"] / 2 + 10, text=text)

    def _dimensions(self, plan: DesignPlan, view: str, ox: float, oy: float) -> None:
        """按视图放置关键尺寸。"""
        for spec in plan.feature_tree:
            p = spec.params
            if view == "front" and spec.kind == "boss":
                pos = p.get("position", [0, 0])
                self.s.add_dim_radial((ox + pos[0], oy + pos[1]),
                                      (ox + pos[0] + p["diameter"] / 2, oy + pos[1]),
                                      text=f"Ø{p['diameter']:g}")
            elif view == "front" and spec.kind == "annular_sector":
                c = p.get("center", [0, 0])
                self.s.add_dim_radial((ox + c[0], oy + c[1]),
                                      (ox + c[0] + p["outer_r"], oy + c[1]),
                                      text=f"R{p['outer_r']:g}")
            elif view == "top" and spec.kind in ("plate", "annular_sector", "extrude", "boss"):
                self.s.add_text(f"H={p.get('height', 0):g}", (ox + 20, oy - 20),
                                height=3.5, layer="dim")
        # 中心距/关键线性尺寸
        env = plan.parameters.get("envelope_xy")
        if view == "front" and env:
            self.s.add_dim_aligned((ox + env["x"][0], oy - 20), (ox + env["x"][1], oy - 20),
                                   (ox + (env["x"][0] + env["x"][1]) / 2, oy - 30),
                                   text=f"{env['x'][1] - env['x'][0]:g}")
        self.entities += 1
