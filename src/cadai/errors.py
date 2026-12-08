# -*- coding: utf-8 -*-
"""统一异常体系。

每个流水线阶段捕获的异常都会带着 `stage` 与人类可读的 `detail`，
最终汇总进 BuildReport 的 failure_reason，而不是让整个流程崩溃。
"""
from __future__ import annotations


class CadAiError(Exception):
    """所有 cad-ai-automation 异常的基类。"""

    stage = "general"

    def __init__(self, message: str, *, detail: str = "", hints: list[str] | None = None):
        super().__init__(message)
        self.detail = detail or message
        self.hints = list(hints or [])


class InputValidationError(CadAiError):
    """输入请求 / 图纸数据不合规。"""

    stage = "input_validation"


class DrawingParseError(CadAiError):
    """图纸解析失败或解析后端不可用。"""

    stage = "drawing_parsing"


class MissingParameterError(CadAiError):
    """设计参数缺失且不允许假设（missing_params=error）。"""

    stage = "parameter_mapping"


class BuildError(CadAiError):
    """SolidWorks / AutoCAD 建模或出图阶段失败。"""

    stage = "build"


class ValidationError(CadAiError):
    """模型一致性校验未通过（几何与设计参数不吻合）。"""

    stage = "validation"


class CadBackendUnavailable(CadAiError):
    """本机没有 SolidWorks / AutoCAD 或 COM 注册不可用。"""

    stage = "build"
