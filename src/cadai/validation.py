# -*- coding: utf-8 -*-
"""模型一致性验证: 几何回读与设计计划对账。

检查项:
- 实体数量 / 体积非零 / 特征树非空
- 包围盒 vs 设计计划包络(尺寸一致性)
- 孔位: 核对圆柱面方向、轴线位置与孔径（含线性阵列）
"""
from __future__ import annotations

import hashlib
import json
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

    bodies = []
    # 1) 实体与体积
    try:
        bodies = list(builder.iter_bodies() if hasattr(builder, "iter_bodies")
                      else _iter_bodies(model))
        _add(result, "body_count", len(bodies) == 1, f"实体数量 {len(bodies)}",
             len(bodies), 1)
        volume = 0.0
        for body in bodies:
            try:
                v = body.GetVolume()
            except AttributeError:
                v = body.GetMassProperties(1.0)[3]
            volume += float(v)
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
    if box is None and env is not None:
        _add(result, "envelope", False, "无法读取模型包围盒")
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

    # 一次读取所有圆柱面，避免每个孔都跨 COM 遍历整个模型。
    holes = [spec for spec in plan.feature_tree if spec.kind == "hole"]
    cylinders = _cylinders_mm(bodies) if holes else []
    for spec in holes:
        p = spec.params
        axis = "xyz".index(p.get("axis", "z"))
        diameter = float(p["diameter"])
        pattern = p.get("pattern") or {}
        direction = pattern.get("direction", [1, 0, 0])
        for i in range(max(1, int(pattern.get("count", 1)))):
            pos = list(p["position"])
            if i:
                for j in range(len(pos)):
                    pos[j] += direction[j] * float(pattern.get("spacing", 0)) * i
            if len(pos) == 2:
                pos.append(0.0)
            name = spec.name if not i else f"{spec.name}_{i}"
            match = next((c for c in cylinders if c["axis"] == axis
                          and abs(c["diameter_mm"] - diameter) <= tolerance_mm
                          and math.hypot(*(c["origin_mm"][j] - pos[j]
                                           for j in range(3) if j != axis)) <= tolerance_mm), None)
            _add(result, f"hole_{name}", match is not None,
                 f"孔 {name} Ø{diameter:g} " + ("已定位" if match else "未找到匹配圆柱面"),
                 match, {"position_mm": pos, "diameter_mm": diameter, "axis": "xyz"[axis]})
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


def _cylinders_mm(bodies: list[Any]) -> list[dict[str, Any]]:
    """只保留可序列化的几何量，轴向允许正反两个方向。"""
    from .solidworks.com_layer import get_member

    cylinders = []
    for body in bodies:
        for face in get_member(body, "GetFaces") or []:
            surf = get_member(face, "GetSurface")
            if surf is None or not get_member(surf, "IsCylinder"):
                continue
            values = get_member(surf, "CylinderParams")
            if values is None or len(values) < 7:
                continue
            params = list(map(float, values))
            direction = params[3:6]
            axis = max(range(3), key=lambda j: abs(direction[j]))
            length = math.hypot(*direction)
            if not length or abs(direction[axis]) / length < 1 - 1e-8:
                continue
            cylinders.append({"axis": axis, "origin_mm": [x * 1000 for x in params[:3]],
                              "diameter_mm": params[6] * 2000})
    return cylinders


def plan_hash(plan: DesignPlan) -> str:
    data = plan.to_dict()
    data["parameters"] = {k: v for k, v in plan.parameters.items() if k != "__plan_hash"}
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def cross_stage_consistency(stages: list[StageResult], plan: DesignPlan) -> ValidationResult:
    """跨阶段一致性: SW 与 AutoCAD 是否都基于同一设计计划产出。"""
    result = ValidationResult()
    produced = [s.stage for s in stages if s.ok]
    expected = plan.parameters.get("__plan_hash")
    if expected:
        _add(result, "single_source_of_truth", plan_hash(plan) == expected,
             f"执行前后计划摘要比对，已产出阶段: {produced}")
    for s in stages:
        ok = s.ok and s.validation.consistent
        detail = "完成" if ok else ("校验未通过" if s.ok else "失败")
        _add(result, f"stage_{s.stage}", ok, s.failure_reason or f"{s.stage} {detail}")
    return result


def ensure_consistent(result: ValidationResult) -> None:
    if not result.consistent:
        raise ValidationError(
            f"一致性校验未通过: {len(result.issues)} 项异常",
            detail="; ".join(i["name"] for i in result.issues[:5]),
        )
