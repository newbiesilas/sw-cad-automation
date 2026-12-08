# -*- coding: utf-8 -*-
"""报告组装与落盘: BuildReport -> report.json + summary.md。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import BuildReport


def render_summary_md(report: BuildReport) -> str:
    lines: list[str] = []
    lines.append("# 建模报告")
    lines.append("")
    lines.append(f"- 状态: **{report.status}**")
    if report.failure_reason:
        lines.append(f"- 失败原因: {report.failure_reason}")
    plan = report.design_plan or {}
    if plan:
        lines.append(f"- 零件: {plan.get('part_name')}  材料: {plan.get('material') or '未指定'}")
        params = plan.get("parameters") or {}
        if params:
            lines.append("")
            lines.append("## 设计参数")
            lines.append("")
            lines.append("| 参数 | 值 |")
            lines.append("|---|---|")
            for key, value in params.items():
                if isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False)
                lines.append(f"| {key} | {value} |")
        if plan.get("missing"):
            lines.append("")
            lines.append("## 缺失参数")
            lines.append("")
            for m in plan["missing"]:
                lines.append(f"- **{m['param']}** (特征 `{m['required_by']}`): {m['question']}")
        if plan.get("assumptions"):
            lines.append("")
            lines.append("## 采用假设")
            lines.append("")
            for a in plan["assumptions"]:
                lines.append(f"- `{a['param']}` = {a['value']} —— {a['reason']}")
    lines.append("")
    lines.append("## 各阶段结果")
    lines.append("")
    for s in report.stages:
        status = "✔" if s.ok else "✘"
        lines.append(f"### {status} {s.stage}")
        if s.failure_reason:
            lines.append(f"- 失败原因: {s.failure_reason}")
        for k, v in s.artifacts.items():
            lines.append(f"- {k}: `{v}`")
        if s.feature_tree:
            lines.append("- 特征:")
            for f in s.feature_tree:
                name = f.get("name", "")
                kind = f.get("kind", "")
                feat = f.get("feature", "")
                lines.append(f"  - {name} ({kind}) -> {feat}")
        checks = s.validation.checks
        if checks:
            lines.append("- 校验:")
            for c in checks:
                mark = "✔" if c.get("ok") else "✘"
                lines.append(f"  - {mark} {c.get('detail')}")
        for w in s.warnings:
            lines.append(f"- 警告: {w}")
    v = report.validation
    lines.append("")
    lines.append("## 总体校验")
    lines.append("")
    for c in v.checks:
        mark = "✔" if c.get("ok") else "✘"
        lines.append(f"- {mark} {c.get('name')}: {c.get('detail')}")
    if report.logs:
        lines.append("")
        lines.append("## 日志")
        lines.append("")
        for line in report.logs:
            lines.append(f"- {line}")
    return "\n".join(lines) + "\n"


def write_report(report: BuildReport, output_dir: str) -> dict[str, str]:
    """写 report.json 与 summary.md, 返回路径字典。"""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "report.json"
    md_path = out / "summary.md"
    json_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_summary_md(report), encoding="utf-8")
    return {"json": str(json_path), "summary": str(md_path)}
