# -*- coding: utf-8 -*-
"""拨叉端到端示例: 图纸 JSON -> 参数映射 -> SolidWorks 建模 + 联动工程图 -> AutoCAD 出图 -> 报告。

用法(在仓库根目录):
    python examples/run_fork.py                # 完整流程(需本机 SolidWorks/AutoCAD)
    python examples/run_fork.py --dry-run      # 只生成设计计划与报告
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cadai.pipeline import run_request  # noqa: E402

HERE = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-autocad", action="store_true")
    parser.add_argument("--no-drawing", action="store_true")
    args = parser.parse_args()

    request = json.loads((HERE / "fork_request.json").read_text(encoding="utf-8"))
    request["input"]["path"] = str(HERE / "fork_drawing.json")
    request["requirements"]["dry_run"] = args.dry_run
    request["requirements"]["autocad"]["enabled"] = not args.no_autocad
    request["requirements"]["solidworks"]["linked_drawing"] = not args.no_drawing
    report = run_request(request)
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    return 0 if report.status != "failed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
