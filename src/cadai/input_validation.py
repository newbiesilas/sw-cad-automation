# -*- coding: utf-8 -*-
"""输入校验：请求级 + 图纸数据级。

- 请求级: 校验 run_request 的 JSON 结构、文件存在性、后端选择、开关与取值。
- 图纸数据级: 校验解析结果（重名、数值范围、孔位越界、尺寸引用悬空等）。
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

from .errors import InputValidationError
from .models import ParsedDrawing, Dimension, Hole

_ALLOWED_UNITS = {"mm", "cm", "m", "inch"}
_ALLOWED_BACKENDS = {"json", "pdf", "image", "auto"}
_ALLOWED_FEATURE_KINDS = {
    "plate", "boss", "hole", "slot", "rib", "fillet", "chamfer",
    "annular_sector", "revolve", "cutout", "extrude",
}
_ALLOWED_PROJECTIONS = {"front", "top", "right", "left", "bottom", "section", "aux", "iso"}


def _require(cond: bool, message: str, *, hints: list[str] | None = None) -> None:
    if not cond:
        raise InputValidationError(message, hints=hints)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_request(request: dict[str, Any]) -> dict[str, Any]:
    """校验并规范化请求 dict；返回浅拷贝的规范化结果。"""
    _require(isinstance(request, dict), "请求必须是 JSON 对象")
    req = dict(request)

    # ---- input ----
    inp = req.get("input")
    _require(isinstance(inp, dict) and inp, "缺少 input 节点", hints=["见 examples/fork_drawing.json"])
    itype = str(inp.get("type", "auto")).lower()
    _require(itype in _ALLOWED_BACKENDS,
             f"input.type 必须是 {sorted(_ALLOWED_BACKENDS)} 之一, 收到 {itype!r}")
    if itype in {"pdf", "image"} or itype == "auto":
        path = inp.get("path")
        _require(isinstance(path, str) and path, f"input.type={itype} 时必须提供 input.path")
        _require(Path(path).exists(), f"图纸文件不存在: {path}")
    if itype == "json":
        data = inp.get("data")
        path = inp.get("path")
        _require(data is not None or (isinstance(path, str) and Path(path).exists()),
                 "input.type=json 时需要 input.data 对象或存在的 input.path")
        if data is not None:
            _require(isinstance(data, dict), "input.data 必须是 JSON 对象")
        if path and data is None:
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except Exception as exc:  # noqa: BLE001
                raise InputValidationError(f"读取图纸 JSON 失败: {exc}") from exc
            req.setdefault("input", {})["data"] = data

    # ---- requirements ----
    reqs = req.get("requirements")
    _require(isinstance(reqs, dict) and reqs, "缺少 requirements 节点")
    _require(isinstance(reqs.get("output_dir"), str) and reqs["output_dir"],
             "requirements.output_dir 不能为空")
    if reqs.get("units"):
        _require(reqs["units"] in _ALLOWED_UNITS, f"units 必须是 {sorted(_ALLOWED_UNITS)}")
    if reqs.get("missing_params"):
        _require(reqs["missing_params"] in {"error", "warn"},
                 "requirements.missing_params 只能是 error|warn")
    if reqs.get("assumptions"):
        _require(reqs["assumptions"] in {"allow", "forbid"},
                 "requirements.assumptions 只能是 allow|forbid")
    if reqs.get("tolerance_units"):
        _require(reqs["tolerance_units"] in {"drawing", "mm", "um"},
                 "requirements.tolerance_units 只能是 drawing|mm|um")

    tol = reqs.get("tolerance_mm", 0.5)
    _require(type(tol) in (int, float) and math.isfinite(tol) and tol >= 0,
             "requirements.tolerance_mm 必须是非负有限数")
    if "dry_run" in reqs:
        _require(isinstance(reqs["dry_run"], bool), "requirements.dry_run 必须是 bool")

    # ---- cad 开关 ----
    for key in ("solidworks", "autocad"):
        node = reqs.get(key)
        if node is None:
            continue
        _require(isinstance(node, (bool, dict)), f"requirements.{key} 只能是 bool 或对象")
        if isinstance(node, dict):
            for flag in ("build", "linked_drawing", "enabled", "visible", "fully_define"):
                if flag in node:
                    _require(isinstance(node[flag], bool), f"requirements.{key}.{flag} 必须是 bool")

    # ---- 附加图纸(可选) ----
    extra = req.get("extra_drawings")
    if extra is not None:
        _require(isinstance(extra, list), "extra_drawings 必须是数组")
        for item in extra:
            _require(isinstance(item, dict) and isinstance(item.get("path"), str),
                     "extra_drawings 每项需含 path 字符串")
    return req


# ---------------------------------------------------------------- 图纸数据

_DIM_KINDS = {"linear", "diameter", "radius", "angle", "depth", "thickness"}


def validate_drawing_data(data: dict[str, Any]) -> ParsedDrawing:
    """把 JSON 图纸数据转成 ParsedDrawing，并做语义校验。"""
    _require(isinstance(data, dict), "图纸 JSON 顶层必须是对象")

    units = str(data.get("units", "mm"))
    _require(units in _ALLOWED_UNITS, f"units 必须是 {sorted(_ALLOWED_UNITS)}")
    factor = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "inch": 25.4}[units]

    drawing = ParsedDrawing(units=units)
    drawing.meta.update({k: v for k, v in data.get("meta", {}).items() if k not in ("backend", "source")})
    if isinstance(data.get("confidence"), (int, float)):
        drawing.confidence = float(data["confidence"])
    drawing.warnings = list(data.get("warnings") or [])

    # 标题栏
    tb = data.get("title_block") or {}
    if isinstance(tb, dict):
        from .models import TitleBlock
        drawing.title_block = TitleBlock(
            part_name=str(tb.get("part_name", "")),
            material=str(tb.get("material", "")),
            quantity=int(tb.get("quantity", 1) or 1),
            scale=str(tb.get("scale", "1:1")),
            drawing_no=str(tb.get("drawing_no", "")),
        )

    # 视图
    from .models import DrawingView
    seen_views: set[str] = set()
    for v in data.get("views") or []:
        _require(isinstance(v, dict), "views 每项必须是对象")
        name = str(v.get("name", ""))
        _require(name, "视图缺少 name")
        _require(name not in seen_views, f"视图重名: {name}")
        seen_views.add(name)
        proj = str(v.get("projection", "front"))
        _require(proj in _ALLOWED_PROJECTIONS, f"视图 {name} 的 projection {proj!r} 非法")
        drawing.views.append(DrawingView(
            name=name, projection=proj,
            notes=str(v.get("notes", "")), meta={k: x for k, x in v.items() if k not in {"name", "projection", "notes"}},
        ))

    # 尺寸
    seen_dims: set[str] = set()
    for d in data.get("dimensions") or []:
        _require(isinstance(d, dict) and d.get("name"), "dimensions 每项需含 name")
        name = str(d["name"])
        _require(name not in seen_dims, f"尺寸重名: {name}")
        seen_dims.add(name)
        kind = str(d.get("kind", "linear"))
        _require(kind in _DIM_KINDS, f"尺寸 {name} 的 kind {kind!r} 非法")
        _require(_is_number(d.get("value")), f"尺寸 {name} 缺少数值 value")
        value = float(d["value"])
        _require(value >= 0, f"尺寸 {name} 不能为负: {value}")
        dim = Dimension(name=name, kind=kind, value=value * factor,
                        refs=[str(r) for r in (d.get("refs") or [])],
                        text=str(d.get("text", "")))
        if _is_number(d.get("tol_upper")):
            dim.tol_upper = float(d["tol_upper"]) * factor
        if _is_number(d.get("tol_lower")):
            dim.tol_lower = float(d["tol_lower"]) * factor
        drawing.dimensions.append(dim)

    # 孔位
    from .models import Hole
    seen_holes: set[str] = set()
    for h in data.get("holes") or []:
        _require(isinstance(h, dict) and h.get("name"), "holes 每项需含 name")
        name = str(h["name"])
        _require(name not in seen_holes, f"孔重名: {name}")
        seen_holes.add(name)
        _require(_is_number(h.get("diameter")) and float(h["diameter"]) > 0,
                 f"孔 {name} 缺少有效 diameter")
        pos = h.get("position")
        _require(isinstance(pos, list) and len(pos) in (2, 3) and all(_is_number(x) for x in pos),
                 f"孔 {name} 的 position 必须是 2/3 个数值")
        hole = Hole(name=name, diameter=float(h["diameter"]) * factor,
                    position=[float(x) * factor for x in pos],
                    thru=bool(h.get("thru", True)),
                    axis=str(h.get("axis", "z")),
                    tolerance=str(h.get("tolerance", "")),
                    thread=str(h.get("thread", "")))
        if _is_number(h.get("depth")):
            hole.depth = float(h["depth"]) * factor
        if h.get("pattern"):
            _require(isinstance(h["pattern"], dict), f"孔 {name} 的 pattern 必须是对象")
            hole.pattern = dict(h["pattern"])
        drawing.holes.append(hole)

    # 公差
    from .models import Tolerance
    for t in data.get("tolerances") or []:
        _require(isinstance(t, dict) and t.get("name") and t.get("applies_to"),
                 "tolerances 每项需含 name 与 applies_to")
        drawing.tolerances.append(Tolerance(
            name=str(t["name"]), kind=str(t.get("kind", "dimension")),
            applies_to=str(t["applies_to"]),
            value=t.get("value"), symbol=str(t.get("symbol", "")),
            datum=str(t.get("datum", "")),
        ))

    # 特征
    from .models import Feature
    seen_feats: set[str] = set()
    for f in data.get("features") or []:
        _require(isinstance(f, dict) and f.get("name") and f.get("kind"),
                 "features 每项需含 name 与 kind")
        name = str(f["name"])
        _require(name not in seen_feats, f"特征重名: {name}")
        seen_feats.add(name)
        kind = str(f["kind"])
        _require(kind in _ALLOWED_FEATURE_KINDS, f"特征 {name} 的 kind {kind!r} 不受支持")
        drawing.features.append(Feature(
            name=name, kind=kind,
            params={k: v for k, v in (f.get("params") or {}).items()},
            view=str(f.get("view", "")),
        ))

    # 引用悬空检查
    known = seen_dims | seen_holes | seen_feats | seen_views
    for dim in drawing.dimensions:
        dangling = [r for r in dim.refs if r and r not in known]
        if dangling:
            drawing.warnings.append(f"尺寸 {dim.name} 引用了未知对象: {dangling}")
    for tol in drawing.tolerances:
        if tol.applies_to not in known:
            drawing.warnings.append(f"公差 {tol.name} 的对象 {tol.applies_to!r} 未定义")
    for hole in drawing.holes:
        if hole.axis not in {"x", "y", "z"}:
            raise InputValidationError(f"孔 {hole.name} 的 axis 只能是 x|y|z")

    if not drawing.features and not (drawing.dimensions and drawing.holes):
        drawing.warnings.append("图纸既无特征也无尺寸/孔位, 建模信息不足")

    return drawing
