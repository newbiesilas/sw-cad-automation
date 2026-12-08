# -*- coding: utf-8 -*-
"""cad-ai-automation —— 可接入 AI 工作流的 SolidWorks / AutoCAD 自动化 skill。

流水线: 输入校验 -> 图纸解析 -> 参数映射 -> SolidWorks 参数化建模(可选)
       -> 多视图联动工程图(可选) -> AutoCAD 出图(可选) -> 一致性校验 -> 结构化报告。
"""
from __future__ import annotations

from .errors import (
    CadAiError,
    InputValidationError,
    DrawingParseError,
    MissingParameterError,
    BuildError,
    ValidationError,
    CadBackendUnavailable,
)
from .pipeline import Pipeline, run_request
from .models import (
    DrawingView,
    Dimension,
    Hole,
    Tolerance,
    Feature,
    ParsedDrawing,
    FeatureSpec,
    DesignPlan,
    BuildReport,
    ValidationResult,
    StageResult,
)

__version__ = "0.1.0"

__all__ = [
    "CadAiError",
    "InputValidationError",
    "DrawingParseError",
    "MissingParameterError",
    "BuildError",
    "ValidationError",
    "CadBackendUnavailable",
    "Pipeline",
    "run_request",
    "DrawingView",
    "Dimension",
    "Hole",
    "Tolerance",
    "Feature",
    "ParsedDrawing",
    "FeatureSpec",
    "DesignPlan",
    "BuildReport",
    "ValidationResult",
    "StageResult",
    "__version__",
]
