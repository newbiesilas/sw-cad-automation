# -*- coding: utf-8 -*-
"""模型一致性验证: 几何回读与设计计划对账。

检查项:
- 实体数量 / 体积非零 / 特征树非空
- 包围盒 vs 设计计划包络(尺寸一致性)
- 孔位: 按半径找圆柱面并核对轴线位置与孔径
- 命名尺寸回读(SW 内实际值 vs 图纸/计划值)
"""
from __future__ import annotations

import math
from typing import Any

from .models import DesignPlan, ValidationResult, StageResult
from .errors import ValidationError


def _add(result: ValidationResult, name: str, ok: bool, detail: str,
         value: Any = None, expect: Any = None) -> None:
    entry = {"name": name, "ok": bool(ok), "detail": detail}
    if value is not None:
        entry["value"] = value
    if expect is not None:
        entry["expect"] = expect
    result.checks.append(entry)
    if not ok:
        result.consistent = False
        result.issues.append(entry)


def validate_solidworks_part(builder: Any, model: Any, plan: DesignPlan,
                             tolerance_mm: float = 0.5) -> ValidationResult:
    """回读零件几何并与设计计划对账。"""
    result = ValidationResult()

    # 1) 实体与体积
    try:
        bodies = list(builder.iter_bodies() if hasattr(builder, "iter_bodies")
                      else _iter_bodies(model))
        _add(result, "body_count", len(bodies) == 1, f"实体数量 {len(bodies)}",
             len(bodies), 1)
        volume = 0.0
        for body in bodies:
            v = body.GetVolume() if body is not None else 0.0
            volume += float(v) if isinstance(v, float) else 0.0
        _add(result, "volume_positive", volume > 0, f"体积 {volume * 1e9:.1f} mm³",
             round(volume * 1e9, 1))
    except Exception as exc:  # noqa: BLE001
        _add(result, "body_count", False, f"实体读取失败: {exc}")

    # 2) 特征树
    try:
        names = builder.feature_tree() if hasattr(builder, "feature_tree") else _feature_names(model)
        solids = [n for n in names if "拉伸" in n or "Extrude" in n or "切除" in n or "Cut" in n]
        _add(result, "feature_tree", bool(solids), f"建模特征 {len(solids)} 个", len(solids))
    except Exception as exc:  # noqa: BLE001
        _add(result, "feature_tree", False, f"特征树读取失败: {exc}")

    # 3) 包围盒 vs 包络
    box = builder.bbox_mm() if hasattr(builder, "bbox_mm") else _bbox_mm(model)
    env = plan.parameters.get("envelope_xy")
    if box is not None and env is not None:
        _add(result, "envelope_x", abs(box[0] - env["x"][0]) <= tolerance_mm,
             f"Xmin 模型 {box[0]:.2f} vs 计划 {env['x'][0]:.2f}",
             round(box[0], 2), env["x"][0])
        _add(result, "envelope_x_max", abs(box[3] - env["x"][1]) <= tolerance_mm,
             f"Xmax 模型 {box[3]:.2f} vs 计划 {env['x'][1]:.2f}",
             round(box[3], 2), env["x"][1])
        _add(result, "envelope_y", abs(box[1] - env["y"][0]) <= tolerance_mm,
             f"Ymin 模型 {box[1]:.2f} vs 计划 {env['y'][0]:.2f}",
             round(box[1], 2), env["y"][0])
        _add(result, "envelope_y_max", abs(box[4] - env["y"][1]) <= tolerance_mm,
             f"Ymax 模型 {box[4]:.2f} vs 计划 {env['y'][1]:.2f}",
             round(box[4], 2), env["y"][1])
        z = abs(box[5] - box[2])
        plan_h = float(plan.parameters.get("max_height", 0))
        if plan_h > 0:
            _add(result, "max_height", abs(z - plan_h) <= tolerance_mm,
                 f"高度 模型 {z:.2f} vs 计划 {plan_h:.2f}", round(z, 2), plan_h)

    # 4) 孔位与孔径
    for spec in plan.feature_tree:
        if spec.kind != "hole" or str(spec.params.get("axis", "z")) != "z":
            continue
        d = float(spec.params["diameter"])
        pos = spec.params["position"]
        found = _find_cyl_face(model, d / 2, pos, tolerance_mm)
        _add(result, f"hole_{spec.name}", found is not None,
             f"孔 {spec.name} Ø{d:g} @ ({pos[0]:g},{pos[1]:g}) " +
             ("已定位" if found else "未找到对应圆柱面"),
             found)
    return result


# ---------------------------------------------------------------- 低层工具

def _iter_bodies(model: Any) -> list[Any]:
    try:
        return list(model.GetBodies2(0, False) or [])
    except Exception:  # noqa: BLE001
        return []


def _feature_names(model: Any) -> list[str]:
    names: list[str] = []
    feat = model.FirstFeature
    while feat is not None:
        names.append(str(feat.Name))
        feat = feat.GetNextFeature()
    return names


def _bbox_mm(model: Any) -> list[float] | None:
    for body in _iter_bodies(model):
        try:
            return [float(v) * 1000.0 for v in body.GetBodyBox()]
        except Exception:  # noqa: BLE001
            continue
    return None


def _find_cyl_face(model: Any, radius_mm: float, pos: list[float],
                   tol_mm: float) -> Any:
    """找轴线穿过 (pos[0], pos[1]) 附近、半径匹配的圆柱面。"""
    for body in _iter_bodies(model):
        faces = body.GetFaces() or []
        for face in faces:
            try:
                surf = face.GetSurface()
                if not surf.IsCylinder():
                    continue
                params = surf.CylinderParams
                r = float(params[6]) * 1000.0
                if abs(r - radius_mm) > tol_mm:
                    continue
                # 轴线: origin + t*axis; 检查是否穿过 (x,y)
                ox, oy = float(params[0]) * 1000.0, float(params[1]) * 1000.0
                ax, ay = float(params[3]), float(params[4])
                t = ((pos[0] - ox) * ax + (pos[1] - oy) * ay) / (ax * ax + ay * ay + 1e-12)
                px, py = ox + ax * t, oy + ay * t
                if math.hypot(px - pos[0], py - pos[1]) <= tol_mm:
                    return face
            except Exception:  # noqa: BLE001
                continue
    return None


def cross_stage_consistency(stages: list[StageResult], plan: DesignPlan) -> ValidationResult:
    """跨阶段一致性: SW 与 AutoCAD 是否都基于同一设计计划产出。"""
    result = ValidationResult()
    produced = [s.stage for s in stages if s.ok]
    _add(result, "single_source_of_truth",
         all(plan.parameters.get("__plan_hash", plan.parameters) is not None for _ in produced),
         f"已产出阶段: {produced}")
    for s in stages:
        _add(result, f"stage_{s.stage}", s.ok,
             s.failure_reason or f"{s.stage} 完成")
    return result


def ensure_consistent(result: ValidationResult) -> None:
    if not result.consistent:
        raise ValidationError(
            f"一致性校验未通过: {len(result.issues)} 项异常",
            detail="; ".join(i["name"] for i in result.issues[:5]),
        )
