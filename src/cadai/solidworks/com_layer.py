# -*- coding: utf-8 -*-
"""SolidWorks COM 连接层(自包含, 无外部 skill 依赖)。

约定: 全部几何量用米(SW API 单位), mm()/deg() 提供换算;
所有 COM 调用带返回值检查与统一异常。
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from ..errors import CadBackendUnavailable, BuildError

try:  # Windows 依赖, Linux/CI 下不导入也不崩溃
    import pythoncom
    import pywintypes
    from win32com.client import Dispatch, GetActiveObject, VARIANT
    HAVE_PYWIN32 = True
except ImportError:  # pragma: no cover - 非 Windows
    pythoncom = pywintypes = None
    Dispatch = GetActiveObject = None
    VARIANT = lambda *a, **k: None  # noqa: E731
    HAVE_PYWIN32 = False

MM_PER_M = 1000.0


def mm(value: float) -> float:
    return float(value) / MM_PER_M


def deg(value: float) -> float:
    import math
    return math.radians(float(value))


def empty_variant() -> Any:
    if VARIANT is None:
        return None
    return VARIANT(pythoncom.VT_DISPATCH, None)


def byref_int() -> Any:
    if VARIANT is None:
        return 0
    return VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)


class SwConnection:
    """连接 / 新建 / 打开 / 保存 / 导出 / 关闭。"""

    def __init__(self, version: int | None = None, visible: bool = True, timeout_s: float = 60.0):
        self.version = version
        self.sw: Any = None
        self.visible = visible
        self.timeout_s = timeout_s
        self._owned: list[Any] = []

    # ------------------------------------------------------------ connect
    def connect(self) -> Any:
        if not HAVE_PYWIN32:
            raise CadBackendUnavailable(
                "本环境缺少 pywin32, 无法进行 SolidWorks 原生操作",
                hints=["pip install pywin32", "或使用 dry-run 模式(仅生成设计计划)"],
            )
        prog_ids: list[str]
        if self.version:
            # SolidWorks 年份 -> 主版本号: 2025 -> 33, 2024 -> 32 ...
            majors = [int(self.version) - 1992, int(self.version)]
            prog_ids = [f"SldWorks.Application.{m}" for m in majors]
        else:
            prog_ids = ["SldWorks.Application"] + [f"SldWorks.Application.{y}" for y in range(35, 25, -1)]
        errors: list[str] = []
        for pid in prog_ids:
            try:
                try:
                    self.sw = GetActiveObject(pid)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{pid}: {exc}")
                    self.sw = Dispatch(pid)
                self.sw.Visible = self.visible
                return self.sw
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{pid}: {exc}")
        raise CadBackendUnavailable(
            "无法连接/启动 SolidWorks (SldWorks.Application 未注册或未安装)",
            hints=["确认已安装 SolidWorks", "或使用 dry-run 模式"],
        )

    @property
    def version_info(self) -> str:
        rev = get_member(self.sw, "RevisionNumber") if self.sw else None
        return str(rev or "unknown")

    # ------------------------------------------------------------ documents
    def new_doc(self, doc_type: str = "part", template: str | None = None) -> Any:
        """doc_type: part|assembly|drawing; 自动定位默认模板。"""
        if template is None:
            template = self._find_template(doc_type)
        model = self.sw.NewDocument(template, 0, 0, 0)
        if model is None:
            # 退回: 空模板名(零件); 装配/工程图必须用模板
            if doc_type == "part":
                model = self.sw.NewDocument("", 0, 0, 0)
        if model is None:
            raise BuildError(f"SolidWorks 新建{doc_type}文档失败")
        self._owned.append(model)
        return model

    def open_part(self, source: Path) -> Any:
        """Reuse an open part without claiming ownership of the user's document."""
        source = source.resolve(strict=True)
        model = get_member(self.sw, "GetOpenDocumentByName", str(source))
        existing = model is not None
        if not existing:
            model = self.sw.OpenDoc6(str(source), 1, 1, "", byref_int(), byref_int())
        if not model or Path(get_member(model, "GetPathName") or "").resolve() != source:
            raise BuildError("不能确认关联源零件路径")
        if not existing:
            self._owned.append(model)
        return model

    def new_part(self, template: str | None = None) -> Any:
        return self.new_doc("part", template)

    def new_assembly(self, template: str | None = None) -> Any:
        return self.new_doc("assembly", template)

    @staticmethod
    def _find_template(doc_type: str) -> str:
        prefs = {"part": 8, "assembly": 9, "drawing": 10}
        pattern = {"part": "*.prtdot", "assembly": "*.asmdot", "drawing": "*.drwdot"}[doc_type]
        import glob as _glob
        if HAVE_PYWIN32:
            try:
                sw_inst = GetActiveObject("SldWorks.Application")  # type: ignore[misc]
            except Exception:  # noqa: BLE001
                sw_inst = None
        else:
            sw_inst = None
        if sw_inst is not None:
            try:
                default = sw_inst.GetUserPreferenceStringValue(prefs[doc_type])
                for root in str(default or "").split(";"):
                    root = root.strip().strip('"')
                    if not root:
                        continue
                    if os.path.isfile(root):
                        return root
                    if os.path.isdir(root):
                        hits = _glob.glob(os.path.join(root, pattern))
                        if hits:
                            return hits[0]
            except Exception:  # noqa: BLE001
                pass
        search = [
            r"C:\ProgramData\SolidWorks\SOLIDWORKS *\templates",
            r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\chinese-simplified",
            r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english",
        ]
        for root in search:
            hits = _glob.glob(os.path.join(root, pattern))
            if hits:
                return hits[0]
        raise BuildError(f"找不到 {doc_type} 模板, 请显式传入 template 路径")

    def save(self, model: Any, path: str | os.PathLike[str]) -> bool:
        p = str(Path(path).resolve())
        parent = Path(p).parent
        parent.mkdir(parents=True, exist_ok=True)
        errors, warnings = byref_int(), byref_int()
        try:
            ok = model.Extension.SaveAs(p, 0, 1, empty_variant(), errors, warnings)
        except Exception:  # noqa: BLE001
            ok = model.SaveAs3(p, 0, 2)
        if not ok:
            raise BuildError(f"保存失败: {p} (errors={getattr(errors, 'value', '?')})")
        return True

    def export_step(self, model: Any, path: str | os.PathLike[str]) -> bool:
        p = str(path)
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        ok = model.SaveAs3(p, 0, 2)
        if not ok:
            raise BuildError(f"STEP 导出失败: {p}")
        return True

    def discard_part(self, model: Any) -> None:
        """重试前仅丢弃本连接刚创建、尚未保存的零件。"""
        if not self._owned or self._owned[-1] is not model:
            raise BuildError("无法确认零件归属，停止重试")
        title = get_member(model, "GetTitle")
        if not isinstance(title, str) or not title.strip() or get_member(model, "GetPathName") != "":
            raise BuildError("无法确认零件为未保存副本，停止重试")
        self.sw.CloseDoc(title)
        self._owned.pop()

    def close_all(self) -> None:
        """只清理本连接创建的文档。空标题可能指向用户当前文档。"""
        pending = []
        for model in reversed(self._owned):
            title = get_member(model, "GetTitle")
            if not isinstance(title, str) or not title.strip():
                pending.append(model)
                continue
            try:
                self.sw.CloseDoc(title)
            except Exception:
                pending.append(model)
        self._owned = pending[::-1]

    def __enter__(self) -> "SwConnection":
        self.connect()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close_all()


def get_member(obj: Any, name: str, *args: Any, default: Any = None) -> Any:
    """兼容 pywin32 动态分派属性/方法差异的安全取值。"""
    try:
        attr = getattr(obj, name)
        if callable(attr) and (args or "_oleobj_" not in getattr(attr, "__dict__", {})):
            return attr(*args)
        return attr
    except Exception:  # noqa: BLE001
        return default
