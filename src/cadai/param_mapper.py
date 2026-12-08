# -*- coding: utf-8 -*-
"""参数映射: ParsedDrawing + 建模要求 -> DesignPlan(特征树 + 参数表 + 缺失项 + 假设)。

原则:
- 图纸里没有的参数 -> missing[] 记录 {param, required_by, question};
  若 requirements.assumptions=allow 且存在工程上合理的默认值, 则写入 assumptions[]
  并直接使用, 否则按 missing_params=error 抛 MissingParameterError。
- 特征参数可以引用尺寸名(字符串), 自动从尺寸表解析数值。
- 构建顺序规范化: 实体(板/凸台/肋/旋转/拉伸) -> 切除(孔/槽/挖除) -> 修饰(圆角/倒角)。
"""
from __future__ import annotations

import math
from typing import Any

from .errors import MissingParameterError
from .models import DesignPlan, FeatureSpec, ParsedDrawing

# kind -> (必需参数, 可选参数, 默认假设)
FEATURE_SCHEMA: dict[str, tuple[set[str], set[str], dict[str, Any]]] = {
    "plate": ({"height"}, {"sketch", "plane", "start_offset", "merge"},
              {"plane": "front", "start_offset": 0.0, "merge": True}),
    "annular_sector": ({"center", "outer_r", "inner_r", "start_deg", "end_deg", "height"},
                       {"tip_x", "plane", "start_offset"},
                       {"center": [0.0, 0.0], "plane": "front", "start_offset": 0.0}),
    "extrude": ({"sketch", "height"}, {"plane", "start_offset", "merge"},
                {"plane": "front", "start_offset": 0.0, "merge": True}),
    "revolve": ({"profile", "axis", "angle_deg"}, {"plane"},
                {"plane": "front", "angle_deg": 360.0}),
    "boss": ({"diameter", "height"}, {"position", "start_offset", "top_diameter"},
             {"position": [0.0, 0.0], "start_offset": 0.0}),
    "hole": ({"diameter", "position"}, {"depth", "axis", "plane", "pattern", "thread"},
             {"depth": 0.0, "axis": "z", "plane": "front"}),
    "slot": ({"length", "width", "position"}, {"depth", "angle_deg", "plane"},
             {"depth": 0.0, "angle_deg": 0.0, "plane": "front"}),
    "rib": ({"profile_points", "width"}, {"plane", "start_z"},
            {"plane": "top", "start_z": 0.0}),
    "fillet": ({"radius", "edges"}, {}, {}),
    "chamfer": ({"distance", "edges"}, {"angle_deg"}, {"angle_deg": 45.0}),
    "cutout": ({"sketch", "depth"}, {"plane", "thru"}, {"plane": "front", "thru": False}),
}

# 构建阶段顺序
SOLID_KINDS = {"plate", "annular_sector", "extrude", "revolve", "boss", "rib"}
CUT_KINDS = {"hole", "slot", "cutout"}
FINISH_KINDS = {"fillet", "chamfer"}


class ParameterMapper:
    """把图纸数据映射为可执行的设计计划。"""

    def __init__(self, requirements: dict[str, Any]):
        self.reqs = dict(requirements)
        self.missing_policy = self.reqs.get("missing_params", "warn")
        self.assume_allowed = self.reqs.get("assumptions", "allow") == "allow"
        self.plan = DesignPlan()
        self._dims: dict[str, float] = {}
        self._holes_by_name: dict[str, Any] = {}

    # ------------------------------------------------------------------
    def map(self, drawing: ParsedDrawing) -> DesignPlan:
        self.plan = DesignPlan(
            part_name=self.reqs.get("part_name") or drawing.title_block.part_name or "part",
            material=self.reqs.get("material") or drawing.title_block.material or "",
            units=drawing.units,
        )
        self._dims = {d.name: d.value for d in drawing.dimensions}
        self._holes_by_name = {h.name: h for h in drawing.holes}

        # 1) 图纸特征 -> 特征树
        specs: list[FeatureSpec] = []
        for feat in drawing.features:
            spec = self._map_feature(feat)
            if spec is not None:
                specs.append(spec)

        # 2) 图纸孔位表 -> 孔特征(若特征树里没有)
        for hole in drawing.holes:
            if not any(s.kind == "hole" and s.name == hole.name for s in specs):
                specs.append(self._hole_to_spec(hole))

        # 3) 公差表 -> 参数(供工程图/校验)
        for tol in drawing.tolerances:
            key = f"tol_{tol.name}"
            self.plan.parameters.setdefault(key, tol.to_dict())

        # 4) 规范化顺序: 实体 -> 切除 -> 修饰
        by_phase = {"solid": [], "cut": [], "finish": []}
        for s in specs:
            if s.kind in SOLID_KINDS:
                by_phase["solid"].append(s)
            elif s.kind in CUT_KINDS:
                by_phase["cut"].append(s)
            elif s.kind in FINISH_KINDS:
                by_phase["finish"].append(s)
            else:
                by_phase["solid"].append(s)
        self.plan.feature_tree = by_phase["solid"] + by_phase["cut"] + by_phase["finish"]

        # 5) 派生参数: 包络、总高、孔位复查
        self._derive_envelope(drawing)

        if self.missing_policy == "error" and self.plan.missing:
            first = self.plan.missing[0]
            raise MissingParameterError(
                f"缺少设计参数 {first['param']} (特征 {first['required_by']})",
                detail=first["question"],
                hints=["把该参数补进图纸 JSON", "或将 requirements.missing_params 改为 warn, 缺失项会进入报告"],
            )
        if self.plan.missing:
            self.plan.notes.append(
                f"缺失参数 {len(self.plan.missing)} 项已列入 missing[], 见报告"
            )
        if self.plan.assumptions:
            self.plan.notes.append(
                f"采用合理假设 {len(self.plan.assumptions)} 项, 见 assumptions[]"
            )
        return self.plan

    # ------------------------------------------------------------------
    def _map_feature(self, feat: Any) -> FeatureSpec | None:
        schema = FEATURE_SCHEMA.get(feat.kind)
        if schema is None:
            self.plan.notes.append(f"不支持的特征类型 {feat.kind}({feat.name}), 已跳过")
            return None
        required, optional, defaults = schema
        params = dict(feat.params)

        # 尺寸引用解析: {"diameter": "d_bore"} -> 数值
        for key, value in list(params.items()):
            if isinstance(value, str) and value in self._dims:
                params[key] = self._dims[value]
            elif isinstance(value, str) and value.startswith("ref:"):
                ref = value[4:]
                if ref in self._dims:
                    params[key] = self._dims[ref]
                else:
                    self._missing(key, feat.name, f"特征 {feat.name} 引用了不存在的尺寸 {ref!r}")

        missing = [p for p in required if p not in params or params[p] is None]
        for p in missing:
            self._missing(p, feat.name, f"特征 {feat.name} 缺少参数 {p}")

        # 默认假设
        for key, default in defaults.items():
            if key not in params:
                if self.assume_allowed and key not in missing:
                    params[key] = default
                    self.plan.assumptions.append({
                        "param": f"{feat.name}.{key}",
                        "value": default,
                        "reason": "工程默认值",
                    })

        # 数值合法性
        for key in params:
            if isinstance(params[key], float) and not math.isfinite(params[key]):
                self._missing(key, feat.name, f"特征 {feat.name}.{key} 数值非法")

        sketch = dict(feat.params.get("sketch") or {})
        if feat.kind == "plate" and "sketch" in params:
            sketch = dict(params.pop("sketch"))
        return FeatureSpec(name=feat.name, kind=feat.kind, params=params,
                           sketch=sketch, parent=feat.view or None)

    def _hole_to_spec(self, hole: Any) -> FeatureSpec:
        params = {
            "diameter": hole.diameter,
            "position": list(hole.position),
            "depth": hole.depth,
            "thru": hole.thru,
            "axis": hole.axis,
        }
        if hole.pattern:
            params["pattern"] = dict(hole.pattern)
        if hole.thread:
            params["thread"] = hole.thread
        spec = FeatureSpec(name=hole.name, kind="hole", params=params)
        if hole.tolerance:
            self.plan.parameters.setdefault(f"tol_{hole.name}", {
                "kind": "dimension", "applies_to": hole.name, "value": hole.tolerance,
            })
        return spec

    def _missing(self, param: str, required_by: str, question: str) -> None:
        entry = {"param": param, "required_by": required_by, "question": question}
        if not any(m["param"] == param and m["required_by"] == required_by for m in self.plan.missing):
            self.plan.missing.append(entry)

    # ------------------------------------------------------------------
    def _derive_envelope(self, drawing: ParsedDrawing) -> None:
        """由特征参数推算包络与关键派生量, 供一致性校验使用。"""
        xs: list[float] = []
        ys: list[float] = []
        z_max = 0.0
        for spec in self.plan.feature_tree:
            p = spec.params
            if spec.kind in ("plate", "annular_sector", "extrude", "cutout"):
                h = float(p.get("height", 0) or 0)
                z_max = max(z_max, h)
                for pt in self._sketch_xy_extents(spec):
                    xs.append(pt[0]); ys.append(pt[1])
            elif spec.kind == "boss":
                pos = p.get("position", [0, 0])
                r = float(p.get("diameter", 0)) / 2
                xs += [pos[0] - r, pos[0] + r]
                ys += [pos[1] - r, pos[1] + r]
                z_max = max(z_max, float(p.get("height", 0) or 0),
                            float(p.get("top_height", 0) or 0))
            elif spec.kind == "rib":
                zs = [float(pt[1]) for pt in p.get("profile_points", [])]
                z_max = max(z_max, max(zs) if zs else 0.0)
            elif spec.kind == "revolve":
                z_max = max(z_max, float(p.get("angle_deg", 0)) and 1.0)
        if xs and ys:
            self.plan.parameters["envelope_xy"] = {
                "x": [min(xs), max(xs)], "y": [min(ys), max(ys)],
            }
        self.plan.parameters["max_height"] = z_max

        # 孔位在包络内?
        if "envelope_xy" in self.plan.parameters:
            env = self.plan.parameters["envelope_xy"]
            for hole in drawing.holes:
                x, y = hole.position[0], hole.position[1]
                inside = env["x"][0] <= x <= env["x"][1] and env["y"][0] <= y <= env["y"][1]
                if not inside:
                    self.plan.notes.append(
                        f"警告: 孔 {hole.name} 位置 ({x:.2f},{y:.2f}) 在包络之外, 请复核"
                    )

    @staticmethod
    def _sketch_xy_extents(spec: FeatureSpec) -> list[tuple[float, float]]:
        sk = dict(spec.sketch or {})
        if spec.kind == "annular_sector" and not sk.get("kind"):
            sk = {"kind": "annular_sector", **spec.params}
        kind = sk.get("kind")
        pts: list[tuple[float, float]] = []
        if kind == "polygon":
            pts = [(float(p[0]), float(p[1])) for p in sk.get("points", [])]
        elif kind == "annular_sector":
            c = sk.get("center", spec.params.get("center", [0, 0]))
            r = float(sk.get("outer_r", spec.params.get("outer_r", 0)))
            a1 = math.radians(float(sk.get("start_deg", 0)))
            a2 = math.radians(float(sk.get("end_deg", 0)))
            for a in (a1, a2, 0.0, math.pi / 2, math.pi):
                pts.append((c[0] + r * math.cos(a), c[1] + r * math.sin(a)))
        elif kind == "rect":
            w = float(sk.get("width", 0)); h = float(sk.get("height", 0))
            o = sk.get("origin", [0, 0])
            pts = [(o[0], o[1]), (o[0] + w, o[1] + h)]
        elif kind == "circle":
            c = sk.get("center", [0, 0]); r = float(sk.get("diameter", 0)) / 2
            pts = [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
        return pts


def map_to_plan(drawing: ParsedDrawing, requirements: dict[str, Any]) -> DesignPlan:
    return ParameterMapper(requirements).map(drawing)
