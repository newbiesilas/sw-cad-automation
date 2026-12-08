# -*- coding: utf-8 -*-
"""AutoCAD COM 会话层(自包含)。AutoCAD 未安装时抛 CadBackendUnavailable。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..errors import CadBackendUnavailable, BuildError

try:
    from win32com.client import Dispatch, GetActiveObject
    HAVE_PYWIN32 = True
except ImportError:  # pragma: no cover
    Dispatch = GetActiveObject = None
    HAVE_PYWIN32 = False


class AutoCADSession:
    """连接/新建/保存 AutoCAD 文档。"""

    def __init__(self, visible: bool = True, version: str | None = None):
        self.app: Any = None
        self.doc: Any = None
        self.visible = visible
        self.version = version
        self.errors: list[str] = []

    def connect(self) -> "AutoCADSession":
        if not HAVE_PYWIN32:
            raise CadBackendUnavailable(
                "本环境缺少 pywin32", hints=["pip install pywin32", "或在无 AutoCAD 机器上使用 dry-run 模式"])
        prog = f"AutoCAD.Application.{self.version}" if self.version else "AutoCAD.Application"
        try:
            try:
                self.app = GetActiveObject(prog)
            except Exception:  # noqa: BLE001
                self.app = Dispatch(prog)
        except Exception as exc:  # noqa: BLE001
            raise CadBackendUnavailable(
                f"无法连接 AutoCAD ({prog}): {exc}",
                hints=["确认已安装 AutoCAD 并注册 COM", "或用 dry-run 模式跳过出图"],
            ) from exc
        try:
            self.app.Visible = self.visible
        except Exception:  # noqa: BLE001
            pass
        try:
            self.doc = self.app.ActiveDocument
        except Exception:  # noqa: BLE001
            self.doc = None
        return self

    def new_document(self, template: str | None = None) -> Any:
        import time
        last = None
        for attempt in range(3):
            try:
                docs = self.app.Documents
                self.doc = docs.Add(template) if template else docs.Add()
                for _ in range(20):
                    try:
                        if self.doc.ModelSpace is not None:
                            return self.doc
                    except Exception as exc:  # noqa: BLE001
                        last = exc
                    time.sleep(1.0)
            except Exception as exc:  # noqa: BLE001
                last = exc
            time.sleep(2.0)
        raise BuildError(
            f"AutoCAD 新建文档失败: {last}",
            detail="本机注册的 AutoCAD.Application 可能不是完整版 AutoCAD(DWG TrueView/ObjectDBX 不支持建模)",
        )

    # ------------------------------------------------------------ 实体
    def add_line(self, p1: tuple[float, float], p2: tuple[float, float], layer: str | None = None) -> Any:
        ent = self.doc.ModelSpace.AddLine(_pt(p1), _pt(p2))
        if layer:
            ent.Layer = layer
        return ent

    def add_circle(self, c: tuple[float, float], r: float, layer: str | None = None) -> Any:
        ent = self.doc.ModelSpace.AddCircle(_pt(c), float(r))
        if layer:
            ent.Layer = layer
        return ent

    def add_arc(self, c: tuple[float, float], r: float, a1_deg: float, a2_deg: float,
                layer: str | None = None) -> Any:
        import math
        ent = self.doc.ModelSpace.AddArc(_pt(c), float(r),
                                         math.radians(a1_deg), math.radians(a2_deg))
        if layer:
            ent.Layer = layer
        return ent

    def add_polyline(self, pts: list[tuple[float, float]], closed: bool = True,
                     layer: str | None = None) -> Any:
        import array
        coords = array.array("d")
        for x, y in pts:
            coords.append(float(x)); coords.append(float(y))
        if closed and pts:
            coords.append(float(pts[0][0])); coords.append(float(pts[0][1]))
        ent = self.doc.ModelSpace.AddPolyline(coords)
        if layer:
            ent.Layer = layer
        return ent

    def add_rect(self, x: float, y: float, w: float, h: float,
                 layer: str | None = None) -> Any:
        return self.add_polyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)],
                                 closed=True, layer=layer)

    def add_text(self, text: str, pos: tuple[float, float], height: float = 2.5,
                 layer: str | None = None) -> Any:
        ent = self.doc.ModelSpace.AddText(str(text), _pt(pos), float(height))
        if layer:
            ent.Layer = layer
        return ent

    def add_dim_aligned(self, p1: tuple[float, float], p2: tuple[float, float],
                        pos: tuple[float, float], text: str = "") -> Any:
        dim = self.doc.ModelSpace.AddDimAligned(_pt(p1), _pt(p2), _pt(pos))
        if text:
            dim.TextOverride = text
        return dim

    def add_dim_radial(self, c: tuple[float, float], pt: tuple[float, float],
                       text: str = "") -> Any:
        dim = self.doc.ModelSpace.AddDimRadial(_pt(c), _pt(pt), 0.0)
        if text:
            dim.TextOverride = text
        return dim

    def add_dim_diametric(self, chord1: tuple[float, float], chord2: tuple[float, float],
                          leader_len: float, text: str = "") -> Any:
        dim = self.doc.ModelSpace.AddDimDiametric(_pt(chord1), _pt(chord2), float(leader_len))
        if text:
            dim.TextOverride = text
        return dim

    def create_layer(self, name: str, color: int = 7, linetype: str = "Continuous") -> None:
        try:
            layer = self.doc.Layers.Add(name)
            layer.Color = color
            layer.Linetype = linetype
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------ 输出
    def regen(self) -> None:
        try:
            self.app.ZoomExtents()
            self.doc.Regen(1)
        except Exception:  # noqa: BLE001
            pass

    def save_as(self, path: str | os.PathLike[str]) -> str:
        p = str(path)
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        fmt = 24 if p.lower().endswith(".dxf") else None  # ac2018_dxf
        try:
            if fmt is not None:
                self.doc.SaveAs(p, True, fmt)
            else:
                self.doc.SaveAs(p)
        except Exception as exc:  # noqa: BLE001
            raise BuildError(f"AutoCAD 保存失败 {p}: {exc}") from exc
        return p


def _pt(p: tuple[float, float]) -> Any:
    """COM 变体点(依赖 win32com 惰性转换)。"""
    from win32com.client import VARIANT
    import pythoncom
    return VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, (float(p[0]), float(p[1]), 0.0))


def _safe(fn):
    """逐实体容错: 单个图元失败不中断整张图, 错误记入 session.errors。"""
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            self.errors.append(f"{fn.__name__}: {exc}")
            return None
    return wrapper


for _name in ("add_line", "add_circle", "add_arc", "add_polyline", "add_rect",
              "add_text", "add_dim_aligned", "add_dim_radial", "add_dim_diametric",
              "create_layer"):
    setattr(AutoCADSession, _name, _safe(getattr(AutoCADSession, _name)))

