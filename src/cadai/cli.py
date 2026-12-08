# -*- coding: utf-8 -*-
"""命令行入口:
  python -m cadai run request.json [--dry-run] [--json report.json]
  python -m cadai doctor
  python -m cadai schema > drawing_schema.example.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .pipeline import run_request


def _cmd_run(args: argparse.Namespace) -> int:
    with open(args.request, "r", encoding="utf-8") as fh:
        request: dict[str, Any] = json.load(fh)
    if args.dry_run:
        request.setdefault("requirements", {})["dry_run"] = True
    report = run_request(request)
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    if args.json:
        Path(args.json).write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report.status != "failed" else 2


def _cmd_doctor(_: argparse.Namespace) -> int:
    checks: list[tuple[str, bool, str]] = []
    # python 版本
    checks.append(("python>=3.10", sys.version_info >= (3, 10), sys.version.split()[0]))
    # pywin32
    try:
        import win32com.client  # noqa: F401
        checks.append(("pywin32", True, "ok"))
    except ImportError:
        checks.append(("pywin32", False, "缺失 (Windows CAD 必需)"))
    # SolidWorks
    try:
        from .solidworks.com_layer import SwConnection
        conn = SwConnection()
        conn.connect()
        checks.append(("SolidWorks", True, conn.version_info))
    except Exception as exc:  # noqa: BLE001
        checks.append(("SolidWorks", False, str(exc)[:120]))
    # AutoCAD
    try:
        from .autocad.acad import AutoCADSession
        AutoCADSession().connect()
        checks.append(("AutoCAD", True, "ok"))
    except Exception as exc:  # noqa: BLE001
        checks.append(("AutoCAD", False, str(exc)[:120]))
    # PDF
    try:
        import fitz  # noqa: F401
        checks.append(("pymupdf(PDF解析)", True, "ok"))
    except ImportError:
        checks.append(("pymupdf(PDF解析)", False, "可选: pip install pymupdf"))
    for name, ok, detail in checks:
        print(f"{'[OK]' if ok else '[--]'} {name}: {detail}")
    return 0


def _cmd_schema(_: argparse.Namespace) -> int:
    from .drawing_parser.image_backend import _SYSTEM_PROMPT
    print("drawing JSON schema (图纸解析接口的标准输入):")
    print(_SYSTEM_PROMPT)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cadai", description="AI 工作流 CAD 自动化: 图纸解析 -> SolidWorks/AutoCAD -> 校验报告")
    parser.add_argument("--version", action="version", version=f"cadai {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    p_run = sub.add_parser("run", help="执行建模请求")
    p_run.add_argument("request", help="请求 JSON 路径")
    p_run.add_argument("--dry-run", action="store_true", help="只生成设计计划, 不启动 CAD")
    p_run.add_argument("--json", help="额外输出报告 JSON 路径")
    p_run.set_defaults(func=_cmd_run)
    p_doc = sub.add_parser("doctor", help="环境自检")
    p_doc.set_defaults(func=_cmd_doctor)
    p_sch = sub.add_parser("schema", help="打印图纸 JSON schema 说明")
    p_sch.set_defaults(func=_cmd_schema)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
