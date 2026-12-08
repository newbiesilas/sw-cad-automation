# -*- coding: utf-8 -*-
"""SolidWorks 后端包。"""
from .com_layer import SwConnection, mm, deg
from .builder import SolidWorksBuilder, build_assembly
from .drawing_link import LinkedDrawing

__all__ = ["SwConnection", "mm", "deg", "SolidWorksBuilder", "build_assembly", "LinkedDrawing"]
