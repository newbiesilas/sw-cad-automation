# -*- coding: utf-8 -*-
"""特征操作: 拉伸 / 切除 / 旋转 / 圆角 / 倒角, 以及实体枚举与竖边定位。"""
from __future__ import annotations

import math
from typing import Any, Iterator

from ..errors import BuildError
from .com_layer import mm, deg, get_member, empty_variant


def _select_sketch_by_name(model: Any, name: str) -> bool:
    return bool(get_member(model.Extension, "SelectByID2", name, "SKETCH", 0, 0, 0,
                           False, 0, empty_variant(), 0))


def _extrude(model: Any, sketch_name: str, depth_m: float, *, cut: bool = False,
             direction: bool = False, start_offset_m: float = 0.0, midplane: bool = False,
             draft_deg: float | None = None) -> Any:
    """FeatureExtrusion3 / FeatureCut4 的统一封装。"""
    model.ClearSelection2(True)
    if not _select_sketch_by_name(model, sketch_name):
        model.ClearSelection2(True)
        sketch = get_member(model, "FeatureByName", sketch_name)
        if (get_member(sketch, "GetTypeName2") != "ProfileFeature"
                or not get_member(sketch, "Select2", False, 0)):
            raise BuildError(f"无法选择草图 {sketch_name}，已停止拉伸")
    t1 = 6 if midplane else 0          # swEndCondBlind / swEndCondMidPlane
    if cut and depth_m <= 0:
        t1 = 1                          # swEndCondThroughAll
        d1 = 0.01
    else:
        d1 = abs(depth_m)
    dchk1 = draft_deg is not None
    ddir1 = False                      # 向内拔模
    dang1 = math.radians(abs(draft_deg or 0.0))
    try:
        if cut:
            both = midplane and depth_m <= 0
            feat = model.FeatureManager.FeatureCut4(
                not both, False, bool(direction), t1, t1 if both else 0, d1, d1 if both else 0.0,
                False, False, False, False, 0.0, 0.0,
                False, False, False, False, False,
                True, True, False, False, False, 3 if start_offset_m else 0,
                abs(start_offset_m), start_offset_m < 0, False)
        else:
            feat = model.FeatureManager.FeatureExtrusion3(
                True, False, bool(direction), t1, 0, d1, 0.0,
                dchk1, False, ddir1, False, dang1, 0.0,
                False, False, False, False,
                True, False, True,
                3 if start_offset_m else 0, abs(start_offset_m), start_offset_m < 0)
    except Exception as exc:  # noqa: BLE001
        raise BuildError(f"拉伸/切除特征创建异常: {exc}") from exc
    if feat is None:
        raise BuildError(f"特征创建失败 (草图 {sketch_name})")
    return feat


def extrude_boss(model: Any, sketch_name: str, depth_m: float, *, direction: bool = False,
                 start_offset_m: float = 0.0, midplane: bool = False,
                 draft_deg: float | None = None) -> Any:
    return _extrude(model, sketch_name, depth_m, cut=False, direction=direction,
                    start_offset_m=start_offset_m, midplane=midplane, draft_deg=draft_deg)


def extrude_cut(model: Any, sketch_name: str, depth_m: float = 0.0, *, direction: bool = True,
                midplane: bool = False, start_offset_m: float = 0.0) -> Any:
    """depth_m<=0 表示完全贯穿; direction=True 切向 +Z(与凸台拉伸方向一致)。"""
    return _extrude(model, sketch_name, depth_m, cut=True,
                    direction=direction, midplane=midplane, start_offset_m=start_offset_m)


def revolve_boss(model: Any, sketch_name: str, angle_deg: float = 360.0) -> Any:
    try:
        feat = model.FeatureManager.Revolve2(True, True, False, False, False,
                                             True, 0, 0, deg(angle_deg), 0, False,
                                             False, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    except Exception as exc:  # noqa: BLE001
        raise BuildError(f"旋转特征失败: {exc}") from exc
    if feat is None:
        raise BuildError("旋转特征失败")
    return feat


def fillet(model: Any, radius_mm: float, edges: list[Any]) -> Any:
    if not edges:
        raise BuildError("圆角: 未提供边线")
    model.ClearSelection2(True)
    for edge in edges:
        if not get_member(edge, "Select4", True, empty_variant()):
            raise BuildError("圆角: 边线选择失败")
    if model.SelectionManager.GetSelectedObjectCount2(-1) != len(edges):
        raise BuildError("圆角选边数量不匹配")
    feat = model.FeatureManager.FeatureFillet(195, mm(radius_mm), 0, 0)
    if feat is None:
        raise BuildError(f"圆角 R{radius_mm:g} 创建失败(几何不允许)")
    return feat


def chamfer(model: Any, distance_mm: float, edges: list[Any], angle_deg: float = 45.0) -> Any:
    if not edges:
        raise BuildError("倒角: 未提供边线")
    model.ClearSelection2(True)
    for edge in edges:
        if not get_member(edge, "Select4", True, empty_variant()):
            raise BuildError("倒角: 边线选择失败")
    if model.SelectionManager.GetSelectedObjectCount2(-1) != len(edges):
        raise BuildError("倒角选边数量不匹配")
    feat = model.FeatureManager.InsertFeatureChamfer(4, 1, mm(distance_mm), deg(angle_deg), 0, 0, 0, 0)
    if feat is None:
        raise BuildError(f"倒角 C{distance_mm:g} 创建失败")
    return feat


# ---------------------------------------------------------------- 几何查询

def iter_bodies(model: Any) -> Iterator[Any]:
    try:
        bodies = model.GetBodies2(0, False) or []
    except Exception:  # noqa: BLE001
        bodies = get_member(model, "GetBodies2", 0, False, default=None) or []
    for body in bodies:
        yield body


def body_bbox_mm(model: Any) -> list[float] | None:
    for body in iter_bodies(model):
        box = get_member(body, "GetBodyBox")
        if box:
            return [float(v) * 1000.0 for v in box]
    return None


def vertical_edges(model: Any):
    """Collect vertical edges once per feature, before the topology changes."""
    for body in iter_bodies(model):
        edges = get_member(body, "GetEdges", default=None) or []
        for edge in edges:
            if not get_member(get_member(edge, "GetCurve"), "IsLine"):
                continue
            a = get_member(get_member(edge, "GetStartVertex"), "GetPoint")
            b = get_member(get_member(edge, "GetEndVertex"), "GetPoint")
            if a and b and math.dist(a[:2], b[:2]) < 1e-8 and abs(a[2] - b[2]) > 1e-8:
                yield a[0] * 1000, a[1] * 1000, edge


def circular_edges(model, x, y, z, diameter):
    """Match a circular edge by centre and diameter in mm."""
    matches = []
    for body in iter_bodies(model):
        for edge in get_member(body, "GetEdges") or []:
            curve = get_member(edge, "GetCurve")
            if not get_member(curve, "IsCircle"):
                continue
            data = get_member(curve, "CircleParams")
            if data and math.dist([v*1000 for v in data[:3]], [x,y,z]) < 0.01 and abs(data[6]*2000 - diameter) < 0.01:
                matches.append(edge)
    return matches


def feature_names(model: Any) -> list[str]:
    """特征树名称(自顶向下)。"""
    names: list[str] = []
    feat = get_member(model, "FirstFeature")
    while feat is not None:
        name = get_member(feat, "Name", default=None)
        if name:
            names.append(str(name))
        feat = get_member(feat, "GetNextFeature")
    return names


def rename_feature_depth(model: Any, feature: Any, name: str) -> bool:
    """把拉伸特征深度尺寸改名为 name, 使其可参数化。"""
    dim = get_member(feature, "GetFirstDisplayDimension")
    if dim is None:
        return False
    try:
        parameter = dim.GetDimension2(0)
        parameter.Name = name
        return parameter.Name == name
    except Exception:  # noqa: BLE001
        return False
