# -*- coding: utf-8 -*-
"""SolidWorks 建模执行器: DesignPlan.feature_tree -> 零件特征 / 简单装配。

支持的特征种类(见 param_mapper.FEATURE_SCHEMA):
  plate / annular_sector / extrude / revolve / boss / rib / hole / slot /
  cutout / fillet / chamfer

坐标约定: 主视图 = XY 平面(Z 为厚度方向), 原点 = 图纸基准点。
Top 基准面局部坐标映射: (x, y) -> (X, -Z)。
"""
from __future__ import annotations

import math
import os
import time
from typing import Any

from ..sector import sector_arcs
from ..errors import BuildError
from ..models import DesignPlan, FeatureSpec, StageResult, ValidationResult
from . import features as F
from .com_layer import SwConnection, mm, get_member
from .sketch import SketchBuilder

TOP_Y_SIGN = -1.0          # Top 基准面: 局部 y = TOP_Y_SIGN * Z
PLANE_ALIASES = {
    "front": ["Front Plane", "前视基准面"],
    "top": ["Top Plane", "上视基准面"],
    "right": ["Right Plane", "右视基准面"],
}


class SolidWorksBuilder:
    """把 DesignPlan 建成可编辑参数化零件。"""

    def __init__(self, conn: SwConnection, *, fully_define: bool = False):
        self.fully_define = fully_define
        self.conn = conn
        self.model: Any = None
        self.params_used: dict[str, Any] = {}
        self.feature_log: list[dict[str, Any]] = []

    # ---------------------------------------------------------------- 入口
    def build_part(self, plan: DesignPlan, output_path: str) -> StageResult:
        """建模并把结果写入 StageResult; 任何异常都转为失败结果, 不向上抛。"""
        result = StageResult(stage="solidworks_build", ok=False)
        restore_prompt = False
        try:
            self.conn.connect()
            # swInputDimValOnCreate: prevent modal dimension prompts only during this job.
            restore_prompt = bool(self.conn.sw.GetUserPreferenceToggle(10))
            if restore_prompt:
                self.conn.sw.SetUserPreferenceToggle(10, False)
                if self.conn.sw.GetUserPreferenceToggle(10):
                    raise BuildError("无法关闭尺寸输入弹窗")
            for attempt in range(2):
                self._build_features(plan)
                if self.model.ForceRebuild3(False):
                    break
                if attempt:
                    raise BuildError("重试后零件仍无法重建，未保存")
                self.conn.discard_part(self.model)
                result.warnings.append("首次重建失败，已丢弃未保存副本并按原计划重新建模")
            self._zoom_fit()
            self.conn.save(self.model, output_path)
            result.ok = True
            result.artifacts["part"] = output_path
        except BuildError as exc:
            result.failure_reason = str(exc)
        except Exception as exc:  # noqa: BLE001
            result.failure_reason = f"{type(exc).__name__}: {exc}"
        finally:
            if restore_prompt:
                try:
                    self.conn.sw.SetUserPreferenceToggle(10, True)
                    if not self.conn.sw.GetUserPreferenceToggle(10):
                        result.warnings.append("请恢复创建尺寸时输入数值选项")
                except Exception:
                    result.warnings.append("无法恢复尺寸输入选项，请检查 SolidWorks 设置")
        result.feature_tree = self.feature_log
        result.parameters_used = dict(self.params_used)
        return result

    def _build_features(self, plan: DesignPlan) -> None:
        self.model = self.conn.new_part()
        self.params_used = {}
        self.feature_log = []
        for spec in plan.feature_tree:
            t0 = time.time()
            feat = self._apply(spec)
            self.feature_log.append({
                "name": spec.name, "kind": spec.kind, "params": spec.params,
                "feature": get_member(feat, "Name", default=None) if feat else None,
                "seconds": round(time.time() - t0, 3),
            })

    # ---------------------------------------------------------------- 特征
    def _apply(self, spec: FeatureSpec) -> Any:
        kind = spec.kind
        p = dict(spec.params)
        plane = str(p.get("plane", "front"))
        try:
            if kind in ("plate", "annular_sector", "extrude", "cutout"):
                return self._apply_extrude(spec, cut=(kind == "cutout"))
            if kind == "revolve":
                return self._apply_revolve(spec)
            if kind == "boss":
                return self._apply_boss(spec)
            if kind == "hole":
                return self._apply_hole(spec)
            if kind == "slot":
                return self._apply_slot(spec)
            if kind == "rib":
                return self._apply_rib(spec)
            if kind == "fillet":
                return self._apply_fillet(spec, chamfer=False)
            if kind == "chamfer":
                return self._apply_fillet(spec, chamfer=True)
            raise BuildError(f"未实现的特征类型: {kind}")
        except BuildError as exc:
            raise BuildError(f"[{spec.name}] {exc}") from exc

    def _start_sketch(self, plane: str) -> SketchBuilder:
        return SketchBuilder(self.model, plane, fully_define=self.fully_define)

    def _record(self, sb: SketchBuilder, spec: FeatureSpec) -> None:
        for name, dim in sb.dimensions.items():
            self.params_used[f"{spec.name}.{name}"] = name
        for w in sb.dim_warnings:
            self.params_used.setdefault("_warnings", []).append(f"{spec.name}: {w}")

    # ---------------------------------------------------------------- 拉伸类
    def _apply_extrude(self, spec: FeatureSpec, cut: bool) -> Any:
        p = spec.params
        height = float(p.get("depth", 0) if cut else p.get("height", 0))
        plane = str(p.get("plane", "front"))
        sb = self._start_sketch(plane)
        with sb:
            self._draw_sketch_shape(sb, spec)
            self._record(sb, spec)
        feat = (F.extrude_cut if cut else F.extrude_boss)(
            self.model, sb.name, mm(height) if not (cut and p.get("thru")) else 0.0,
            direction=cut,
            start_offset_m=mm(float(p.get("start_offset", 0.0))),
            midplane=bool(p.get("midplane", False)),
        )
        if not cut:
            F.rename_feature_depth(self.model, feat, f"{spec.name}_DEPTH")
            self.params_used[f"{spec.name}.height"] = height
        return feat

    def _draw_sketch_shape(self, sb: SketchBuilder, spec: FeatureSpec) -> None:
        sk = dict(spec.sketch or {})
        # annular_sector 的参数直接落在 params 上
        if spec.kind == "annular_sector":
            sk = {"kind": "annular_sector", **spec.params}
        kind = sk.get("kind")
        if not kind:
            raise BuildError(f"特征 {spec.name} 缺少 sketch.kind")
        if kind == "polygon":
            self._shape_polygon(sb, sk)
        elif kind == "annular_sector":
            self._shape_annular(sb, sk)
        elif kind == "rect":
            self._shape_rect(sb, sk)
        elif kind == "circle":
            self._shape_circle(sb, sk)
        elif kind == "profile":
            self._shape_profile(sb, sk)
        else:
            raise BuildError(f"未知草图形状: {kind}")

    # ---------------------------------------------------------------- 草图形状
    @staticmethod
    def _shape_polygon(sb: SketchBuilder, sk: dict[str, Any]) -> None:
        pts = sk.get("points")
        if not isinstance(pts, list) or len(pts) < 3:
            raise BuildError("polygon 需要 >=3 个点")
        for i in range(len(pts)):
            a = pts[i]
            b = pts[(i + 1) % len(pts)]
            sb.line(float(a[0]), float(a[1]), float(b[0]), float(b[1]))

    def _shape_annular(self, sb: SketchBuilder, sk: dict[str, Any]) -> None:
        cx, cy = sk.get("center", [0, 0])
        outer, inner = sector_arcs(sk)
        def point(arc, end):
            r, start, sweep = arc
            a = start + end * sweep
            return cx + r * math.cos(a), cy + r * math.sin(a)

        a, b = point(outer, 0), point(outer, 1)
        c, d = point(inner, 1), point(inner, 0)
        sign = 1 if outer[2] > 0 else -1
        out = sb.arc_pts(cx, cy, *a, *b, sign)
        sb.line(*b, *c)
        inside = sb.arc_pts(cx, cy, *c, *d, -sign)
        sb.line(*d, *a)
        sb.dim_radius("R_OUTER", out, cx + outer[0] * 1.2, cy + 12)
        sb.dim_radius("R_INNER", inside, cx + inner[0] * 0.7, cy - 12)

    @staticmethod
    def _shape_rect(sb: SketchBuilder, sk: dict[str, Any]) -> None:
        w, h = float(sk["width"]), float(sk["height"])
        o = sk.get("origin", [0.0, 0.0])
        x, y = float(o[0]), float(o[1])
        if abs(x + w / 2) < 1e-9 and abs(y + h / 2) < 1e-9:
            sb.centered_rectangle(w, h)
            return
        sb.line(x, y, x + w, y)
        sb.line(x + w, y, x + w, y + h)
        sb.line(x + w, y + h, x, y + h)
        sb.line(x, y + h, x, y)

    @staticmethod
    def _shape_circle(sb: SketchBuilder, sk: dict[str, Any]) -> None:
        c = sk.get("center", [0.0, 0.0])
        ent = sb.circle(float(c[0]), float(c[1]), float(sk["diameter"]) / 2)
        sb.dim_diameter("D", ent, float(c[0]) + float(sk["diameter"]), float(c[1]))

    def _shape_profile(self, sb: SketchBuilder, sk: dict[str, Any]) -> None:
        """Top/Right 平面上的侧轮廓(点列), 用于肋与旋转。"""
        pts = sk.get("points")
        if not isinstance(pts, list) or len(pts) < 2:
            raise BuildError("profile 需要 >=2 个点")
        closed = bool(sk.get("closed", False))
        pairs = [(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
        if not closed:
            pairs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        for a, b in pairs:
            sb.line(float(a[0]), float(a[1]), float(b[0]), float(b[1]))

    # ---------------------------------------------------------------- 凸台/孔/槽/肋
    def _apply_boss(self, spec: FeatureSpec) -> Any:
        p = spec.params
        pos = p.get("position", [0.0, 0.0])
        x, y = float(pos[0]), float(pos[1])
        d = float(p["diameter"])
        h = float(p["height"])
        start = float(p.get("start_offset", 0.0))
        sb = self._start_sketch("front")
        with sb:
            ent = sb.circle(x, y, d / 2)
            sb.dim_diameter(f"D_{spec.name}", ent, x + d, y)
        feat = F.extrude_boss(self.model, sb.name, mm(h), direction=False, start_offset_m=mm(start))
        F.rename_feature_depth(self.model, feat, f"{spec.name}_DEPTH")
        self.params_used[f"{spec.name}.diameter"] = d
        self.params_used[f"{spec.name}.height"] = h
        # 顶部小直径段(如 Ø29/Ø24 台阶)
        if p.get("top_diameter") and p.get("top_height"):
            sb2 = self._start_sketch("front")
            with sb2:
                ent2 = sb2.circle(x, y, float(p["top_diameter"]) / 2)
                sb2.dim_diameter(f"D_{spec.name}_TOP", ent2, x + float(p["top_diameter"]), y)
            upper = float(p["top_height"]) - h
            if upper <= 0:
                raise BuildError("台阶总高必须超过下段高度")
            top = F.extrude_boss(self.model, sb2.name, mm(upper), start_offset_m=mm(start + h))
            F.rename_feature_depth(self.model, top, f"{spec.name}_TOP_DEPTH")
            self.params_used[f"{spec.name}.top_offset"] = start + h
            self.params_used[f"{spec.name}.top_depth"] = upper
        return feat

    def _apply_hole(self, spec: FeatureSpec) -> Any:
        p = spec.params
        pos = p["position"]
        d = float(p["diameter"])
        axis = str(p.get("axis", "z"))
        depth = float(p.get("depth", 0.0) or 0.0)
        pattern = p.get("pattern")
        if axis == "z":
            sb = self._start_sketch("front")
            with sb:
                ent = sb.circle(float(pos[0]), float(pos[1]), d / 2)
                sb.dim_diameter(f"D_{spec.name}", ent, float(pos[0]) + d, float(pos[1]))
            feat = F.extrude_cut(self.model, sb.name, mm(depth) if depth > 0 else 0.0)
        else:
            if axis not in ("x", "y") or len(pos) != 3 or depth > 0:
                raise BuildError("横向孔需要三维坐标，当前仅支持贯穿孔")
            sb = self._start_sketch("top" if axis == "y" else "right")
            u, v = (pos[0], -pos[2]) if axis == "y" else (-pos[2], pos[1])
            with sb:
                ent = sb.circle(u, v, d / 2)
                sb.dim_diameter(f"D_{spec.name}", ent, u + d, v)
            feat = F.extrude_cut(self.model, sb.name, 0.0, midplane=True)
        self.params_used[f"{spec.name}.diameter"] = d
        if pattern:
            self._apply_hole_pattern(spec, pattern)
        return feat

    def _apply_hole_pattern(self, spec: FeatureSpec, pattern: dict[str, Any]) -> None:
        ptype = str(pattern.get("type", "linear")).lower()
        if ptype != "linear":
            raise BuildError(f"暂不支持孔阵列类型 {ptype!r}")
        count = int(pattern.get("count", 1))
        spacing = float(pattern.get("spacing", 0.0))
        direction = pattern.get("direction", [1.0, 0.0, 0.0])
        if count <= 1:
            return
        try:
            # 简易实现: 按方向逐个偏置切孔(与参数化阵列等价, 但特征树更直观)
            d = float(spec.params["diameter"])
            axis = str(spec.params.get("axis", "z"))
            for i in range(1, count):
                pos = [p + direction[j] * spacing * i for j, p in enumerate(spec.params["position"])]
                sub = FeatureSpec(name=f"{spec.name}_{i}", kind="hole",
                                  params={**spec.params, "position": pos, "pattern": None})
                self._apply_hole(sub)
        except BuildError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise BuildError(f"孔阵列失败: {exc}") from exc

    def _apply_slot(self, spec: FeatureSpec) -> Any:
        p = spec.params
        length = float(p["length"])
        width = float(p["width"])
        pos = p["position"]
        angle = float(p.get("angle_deg", 0.0))
        depth = float(p.get("depth", 0.0) or 0.0)
        a = math.radians(angle)
        x, y = float(pos[0]), float(pos[1])
        sb = self._start_sketch(str(p.get("plane", "front")))
        with sb:
            ux, uy = math.cos(a), math.sin(a)
            nx, ny = -uy, ux
            hw = width / 2
            pts = [
                (x - ux * length / 2 + nx * hw, y - uy * length / 2 + ny * hw),
                (x + ux * length / 2 + nx * hw, y + uy * length / 2 + ny * hw),
                (x + ux * length / 2 - nx * hw, y + uy * length / 2 - ny * hw),
                (x - ux * length / 2 - nx * hw, y - uy * length / 2 - ny * hw),
            ]
            for i in range(4):
                sb.line(pts[i][0], pts[i][1], pts[(i + 1) % 4][0], pts[(i + 1) % 4][1])
        return F.extrude_cut(self.model, sb.name, mm(depth) if depth > 0 else 0.0)

    def _apply_rib(self, spec: FeatureSpec) -> Any:
        p = spec.params
        pts = p["profile_points"]              # [[x, z], ...] 侧轮廓
        width = float(p["width"])
        plane = str(p.get("plane", "top"))
        sb = self._start_sketch(plane)
        with sb:
            mapped = [(float(pt[0]), TOP_Y_SIGN * float(pt[1])) for pt in pts]
            pairs = [(mapped[i], mapped[i + 1]) for i in range(len(mapped) - 1)]
            if len(mapped) > 2:
                pairs.append((mapped[-1], mapped[0]))
            for a, b in pairs:
                sb.line(a[0], a[1], b[0], b[1])
        return F.extrude_boss(self.model, sb.name, mm(width), direction=False, midplane=True)

    def _apply_revolve(self, spec: FeatureSpec) -> Any:
        p = spec.params
        pts = p["profile"]
        axis = p.get("axis", [0.0, 0.0, 0.0, 1.0])
        sb = self._start_sketch(str(p.get("plane", "front")))
        with sb:
            for i in range(len(pts) - 1):
                a, b = pts[i], pts[i + 1]
                sb.line(float(a[0]), float(a[1]), float(b[0]), float(b[1]))
            if len(pts) > 2:
                sb.line(float(pts[-1][0]), float(pts[-1][1]), float(pts[0][0]), float(pts[0][1]))
            # 旋转轴中心线
            self.model.SketchManager.CreateCenterLine(
                mm(axis[0]), mm(axis[1]), 0, mm(axis[2]), mm(axis[3]), 0)
        return F.revolve_boss(self.model, sb.name, float(p.get("angle_deg", 360.0)))

    def _apply_fillet(self, spec: FeatureSpec, chamfer: bool) -> Any:
        p = spec.params
        edges_raw = p.get("edges", [])
        edges: list[Any] = []
        vertical = None
        for e in edges_raw:
            if isinstance(e, dict) and "circle" in e:
                matches = F.circular_edges(self.model, *e["circle"])
            else:
                if vertical is None:
                    vertical = list(F.vertical_edges(self.model))
                matches = [edge for x, y, edge in vertical
                           if math.hypot(x - e[0], y - e[1]) <= float(p.get("tol_mm", 1.5))]
            if len(matches) != 1:
                raise BuildError(f"{spec.name}: 边 {e} 匹配到 {len(matches)} 条，要求唯一")
            if any(matches[0] is edge for edge in edges):
                raise BuildError(f"{spec.name}: 重复选边 {e}")
            edges.append(matches[0])
        if not edges:
            raise BuildError(f"圆角/倒角 {spec.name}: 找不到指定位置的竖边")
        self.params_used[f"{spec.name}.selected_edges"] = len(edges)
        if chamfer:
            return F.chamfer(self.model, float(p["distance"]), edges,
                             float(p.get("angle_deg", 45.0)))
        return F.fillet(self.model, float(p["radius"]), edges)

    # ---------------------------------------------------------------- 工具
    def _zoom_fit(self) -> None:
        try:
            self.model.ViewZoomtofit2()
            self.model.ClearSelection2(True)
        except Exception:  # noqa: BLE001
            pass

    def bbox_mm(self) -> list[float] | None:
        return F.body_bbox_mm(self.model)

    def feature_tree(self) -> list[str]:
        return F.feature_names(self.model)

    def read_named_dimension(self, name: str, sketch: str = "Sketch1") -> float | None:
        try:
            param = self.model.Parameter(f"{name}@{sketch}")
            return float(param.SystemValue) * 1000.0 if param else None
        except Exception:  # noqa: BLE001
            return None


# ---------------------------------------------------------------- 装配(基础)

def build_assembly(conn: SwConnection, part_paths: list[str],
                   placements: list[dict[str, Any]] | None,
                   mates: list[dict[str, Any]] | None,
                   output_path: str) -> StageResult:
    """插入零件(可选位姿)并创建同心/重合配合。mates 项:
    {"type": "concentric", "a": {"component": 0, "diameter": 29.0},
     "b": {"component": 1, "diameter": 29.0}}
    """
    result = StageResult(stage="solidworks_assembly", ok=False)
    try:
        conn.connect()
        asm = conn.new_assembly()
        components: list[Any] = []
        for i, path in enumerate(part_paths):
            place = (placements or [None] * len(part_paths))[i] or {}
            comp = asm.AddComponent5(
                os.path.abspath(path), 0, "", False, "",
                mm(place.get("x", 0.0)), mm(place.get("y", 0.0)), mm(place.get("z", 0.0)))
            if comp is None:
                raise BuildError(f"插入零件失败: {path}")
            components.append(comp)
        for mate in (mates or []):
            _apply_mate(asm, components, mate)
        asm.ForceRebuild3(False)
        conn.save(asm, output_path)
        result.ok = True
        result.artifacts["assembly"] = output_path
        result.feature_tree = [{"name": c.Name2} for c in components]
    except BuildError as exc:
        result.failure_reason = str(exc)
    except Exception as exc:  # noqa: BLE001
        result.failure_reason = f"{type(exc).__name__}: {exc}"
    return result


def _apply_mate(asm: Any, components: list[Any], mate: dict[str, Any]) -> None:
    mtype = str(mate.get("type", "concentric")).lower()
    if mtype != "concentric":
        raise BuildError(f"暂不支持配合类型 {mtype!r}")
    a, b = mate["a"], mate["b"]
    face_a = _cyl_face(components[int(a["component"])], float(a["diameter"]))
    face_b = _cyl_face(components[int(b["component"])], float(b["diameter"]))
    if face_a is None or face_b is None:
        raise BuildError("同心配合: 找不到指定直径的圆柱面")
    ea = components[int(a["component"])].GetCorresponding(face_a)
    eb = components[int(b["component"])].GetCorresponding(face_b)
    if ea is None or eb is None:
        raise BuildError("同心配合: 实体映射失败")
    asm.ClearSelection2(True)
    ea.Select4(True, None)
    eb.Select4(True, None)
    mate_feat = asm.AddMate5(1, 0, False, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                             False, False, 0, None)
    if mate_feat is None:
        raise BuildError("同心配合创建失败")


def _cyl_face(component: Any, diameter_mm: float) -> Any:
    part = get_member(component, "GetModelDoc2")
    if part is None:
        return None
    target_r = diameter_mm / 2
    for body in F.iter_bodies(part):
        for face in get_member(body, "GetFaces", default=None) or []:
            surf = get_member(face, "GetSurface")
            if surf is None or not get_member(surf, "IsCylinder"):
                continue
            params = get_member(surf, "CylinderParams")
            if params and abs(float(params[6]) * 1000.0 - target_r) < 0.01:
                return face
    return None


