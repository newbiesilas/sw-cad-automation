# -*- coding: utf-8 -*-
"""核心数据模型（dataclass）。

三组对象:
1. ParsedDrawing   —— 图纸解析输出（视图 / 尺寸 / 公差 / 孔位 / 特征 / 标题栏）
2. DesignPlan      —— 参数映射输出（设计参数表 + 缺失项 + 假设 + 特征树）
3. BuildReport     —— 全流程输出（各阶段结果、特征树、参数、校验、失败原因）
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


def _compact(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if v is not None and v != [] and v != {}}


# ---------------------------------------------------------------- 图纸解析

@dataclass
class DrawingView:
    """一个视图。"""

    name: str                                   # 如 main / side / section_AA
    projection: str = "front"                   # front | top | right | left | section | aux | iso
    notes: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _compact(asdict(self))


@dataclass
class Dimension:
    """一个尺寸标注。value 单位按 ParsedDrawing.units。"""

    name: str                                   # 唯一名称
    kind: str                                   # linear | diameter | radius | angle | depth | thickness
    value: float
    refs: list[str] = field(default_factory=list)      # 标注对象（特征名 / 基准名）
    tol_upper: float | None = None               # 上偏差（如 +0.018）
    tol_lower: float | None = None               # 下偏差（如 0）
    text: str = ""                               # 图纸原文（如 Ø16H7）
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _compact(asdict(self))


@dataclass
class Hole:
    """孔位信息。position 与图纸主视图坐标系一致（x, y 或 x, y, z）。"""

    name: str
    diameter: float
    position: list[float]                        # [x, y] 或 [x, y, z]
    depth: float = 0.0                           # 0 = 通孔
    thru: bool = True
    axis: str = "z"                              # z=垂直于主视图平面; x/y=横向孔
    tolerance: str = ""                          # H7 / M6 ...
    thread: str = ""                             # M8 / M8x1.25 ...
    pattern: dict[str, Any] | None = None        # 阵列: {"type":"linear","count":n,"spacing":d,...}
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _compact(asdict(self))


@dataclass
class Tolerance:
    """公差 / 形位公差框。"""

    name: str
    kind: str                                    # dimension | frame
    applies_to: str                              # 特征名 / 孔名 / 尺寸名
    value: str | float | None = None             # 如 "H7" 或 0.025
    symbol: str = ""                             # perpendicularity | position | concentricity ...
    datum: str = ""                              # 基准 A / B ...
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _compact(asdict(self))


@dataclass
class Feature:
    """图纸中识别到的特征（尚未参数化）。"""

    name: str
    kind: str                                    # plate | boss | hole | slot | rib | fillet | chamfer | ...
    params: dict[str, Any] = field(default_factory=dict)
    view: str = ""                               # 出现在哪个视图
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _compact(asdict(self))


@dataclass
class TitleBlock:
    part_name: str = ""
    material: str = ""
    quantity: int = 1
    scale: str = "1:1"
    drawing_no: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _compact(asdict(self))


@dataclass
class ParsedDrawing:
    """图纸解析的统一输出。"""

    units: str = "mm"
    views: list[DrawingView] = field(default_factory=list)
    dimensions: list[Dimension] = field(default_factory=list)
    holes: list[Hole] = field(default_factory=list)
    tolerances: list[Tolerance] = field(default_factory=list)
    features: list[Feature] = field(default_factory=list)
    title_block: TitleBlock = field(default_factory=TitleBlock)
    confidence: float = 1.0                      # 0~1, 自动解析后端给出, 人工/JSON=1.0
    warnings: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = {
            "units": self.units,
            "views": [v.to_dict() for v in self.views],
            "dimensions": [x.to_dict() for x in self.dimensions],
            "holes": [h.to_dict() for h in self.holes],
            "tolerances": [t.to_dict() for t in self.tolerances],
            "features": [f.to_dict() for f in self.features],
            "title_block": self.title_block.to_dict(),
            "confidence": self.confidence,
        }
        if self.warnings:
            d["warnings"] = self.warnings
        if self.meta:
            d["meta"] = self.meta
        return d


# ---------------------------------------------------------------- 参数映射

@dataclass
class FeatureSpec:
    """参数化特征（构建顺序 = 列表顺序）。"""

    name: str
    kind: str                                    # 见 builder 支持清单
    params: dict[str, Any] = field(default_factory=dict)
    sketch: dict[str, Any] = field(default_factory=dict)
    parent: str | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return _compact(asdict(self))


@dataclass
class DesignPlan:
    """参数映射结果：可直接交给 CAD 后端执行。"""

    part_name: str = "part"
    material: str = ""
    units: str = "mm"
    parameters: dict[str, Any] = field(default_factory=dict)   # 设计参数表（含派生值）
    feature_tree: list[FeatureSpec] = field(default_factory=list)
    missing: list[dict[str, Any]] = field(default_factory=list)  # {param, required_by, question}
    assumptions: list[dict[str, Any]] = field(default_factory=list)  # {param, value, reason}
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "part_name": self.part_name,
            "material": self.material,
            "units": self.units,
            "parameters": self.parameters,
            "feature_tree": [f.to_dict() for f in self.feature_tree],
            "missing": self.missing,
            "assumptions": self.assumptions,
            "notes": self.notes,
        }


# ---------------------------------------------------------------- 结果

@dataclass
class ValidationResult:
    consistent: bool = True
    checks: list[dict[str, Any]] = field(default_factory=list)
    issues: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"consistent": self.consistent, "checks": self.checks, "issues": self.issues}


@dataclass
class StageResult:
    """一个阶段（sw 建模 / 工程图 / autocad 出图）的结果。"""

    stage: str
    ok: bool
    artifacts: dict[str, Any] = field(default_factory=dict)   # 文件路径等
    feature_tree: list[dict[str, Any]] = field(default_factory=list)
    parameters_used: dict[str, Any] = field(default_factory=dict)
    validation: ValidationResult = field(default_factory=ValidationResult)
    failure_reason: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = {"stage": self.stage, "ok": self.ok, "artifacts": self.artifacts}
        if self.feature_tree:
            d["feature_tree"] = self.feature_tree
        if self.parameters_used:
            d["parameters_used"] = self.parameters_used
        d["validation"] = self.validation.to_dict()
        if self.failure_reason:
            d["failure_reason"] = self.failure_reason
        if self.warnings:
            d["warnings"] = self.warnings
        return d


@dataclass
class BuildReport:
    """全流程总报告（可直接 JSON 序列化）。"""

    status: str = "ok"                           # ok | partial | failed
    drawing: dict[str, Any] = field(default_factory=dict)      # ParsedDrawing.to_dict()
    design_plan: dict[str, Any] = field(default_factory=dict)  # DesignPlan.to_dict()
    stages: list[StageResult] = field(default_factory=list)
    validation: ValidationResult = field(default_factory=ValidationResult)
    failure_reason: str = ""
    logs: list[str] = field(default_factory=list)

    def add_log(self, line: str) -> None:
        self.logs.append(line)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"status": self.status}
        if self.drawing:
            d["drawing"] = self.drawing
        if self.design_plan:
            d["design_plan"] = self.design_plan
        d["stages"] = [s.to_dict() for s in self.stages]
        d["validation"] = self.validation.to_dict()
        if self.failure_reason:
            d["failure_reason"] = self.failure_reason
        if self.logs:
            d["logs"] = self.logs
        return d
