# -*- coding: utf-8 -*-
"""流水线编排: 每阶段独立捕获异常, 阶段失败不阻断其它阶段, 最终总是产出报告。

阶段: input_validation -> drawing_parsing -> parameter_mapping
    -> solidworks_build -> solidworks_linked_drawing -> autocad_drawing
    -> validation -> report
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .errors import CadAiError, InputValidationError, DrawingParseError, BuildError
from .models import BuildReport, DesignPlan, ParsedDrawing, StageResult, ValidationResult
from .input_validation import validate_request
from .drawing_parser import parse_drawing
from .param_mapper import map_to_plan
from . import validation as validation_mod
from .report import write_report


class Pipeline:
    """端到端执行器。"""

    def __init__(self, request: dict[str, Any]):
        self.request = request
        self.report = BuildReport()

    # ------------------------------------------------------------------
    def run(self) -> BuildReport:
        """执行全流程; 永不抛出(所有失败进入报告)。"""
        report = self.report
        output_dir = None
        try:
            # 1) 输入校验
            self.request = validate_request(self.request)
            reqs: dict[str, Any] = self.request["requirements"]
            output_dir = str(reqs["output_dir"])
            report.add_log("输入校验通过")
            if reqs.get("dry_run"):
                report.add_log("dry-run: 只生成设计计划, 不启动 CAD")

            # 2) 图纸解析
            try:
                drawing = parse_drawing(self.request)
                report.drawing = drawing.to_dict()
                report.add_log(f"图纸解析完成 (置信度 {drawing.confidence:.2f})")
                for w in drawing.warnings:
                    report.add_log(f"解析警告: {w}")
            except DrawingParseError as exc:
                report.failure_reason = str(exc)
                report.status = "failed"
                write_report(report, output_dir)
                return report

            # 3) 参数映射
            plan = map_to_plan(drawing, reqs)
            plan.parameters["__plan_hash"] = _plan_hash(plan)
            report.design_plan = plan.to_dict()
            report.add_log(f"参数映射完成: {len(plan.feature_tree)} 个特征, "
                           f"缺失 {len(plan.missing)}, 假设 {len(plan.assumptions)}")

            # 4) SolidWorks 建模
            sw_cfg = _cfg(reqs, "solidworks")
            if sw_cfg.get("build", True) and not reqs.get("dry_run"):
                stage = self._stage_solidworks(plan, reqs, drawing)
                report.stages.append(stage)
            else:
                report.add_log("跳过 SolidWorks 建模" + (" (dry-run)" if reqs.get("dry_run") else ""))

            # 5) SolidWorks 联动工程图
            sw_stage = _find(report.stages, "solidworks_build")
            part_path = (sw_stage.artifacts.get("part") if sw_stage else None)
            if (sw_cfg.get("linked_drawing", False) and part_path and not reqs.get("dry_run")):
                stage = self._stage_linked_drawing(part_path, plan, reqs)
                report.stages.append(stage)
            elif sw_cfg.get("linked_drawing"):
                report.add_log("联动工程图跳过: 零件未成功生成" if not reqs.get("dry_run")
                               else "联动工程图跳过 (dry-run)")

            # 6) AutoCAD 出图
            acad_cfg = _cfg(reqs, "autocad")
            if acad_cfg.get("enabled", False) and not reqs.get("dry_run"):
                stage = self._stage_autocad(plan, reqs)
                report.stages.append(stage)
            else:
                report.add_log("跳过 AutoCAD 出图" + (" (dry-run)" if reqs.get("dry_run") else ""))

            # 7) 总校验
            report.validation = validation_mod.cross_stage_consistency(report.stages, plan)
            if any(not s.validation.consistent for s in report.stages if not s.ok is False):
                report.validation.consistent = all(
                    s.validation.consistent for s in report.stages if s.ok)
            report.status = _overall_status(report)

        except InputValidationError as exc:
            report.status = "failed"
            report.failure_reason = f"输入校验失败: {exc.detail}"
            report.add_log(report.failure_reason)
        except CadAiError as exc:
            report.status = "failed"
            report.failure_reason = f"[{exc.stage}] {exc.detail}"
            report.add_log(report.failure_reason)
        except Exception as exc:  # noqa: BLE001
            report.status = "failed"
            report.failure_reason = f"未预期异常 {type(exc).__name__}: {exc}"
            report.add_log(report.failure_reason)

        # 输入校验通过前没有可信的输出目录，避免覆盖当前目录的报告。
        if output_dir is None:
            return report
        try:
            written = write_report(report, output_dir)
            for kind, path in written.items():
                report.add_log(f"报告已写入: {path}")
        except Exception as exc:  # noqa: BLE001
            report.add_log(f"报告写入失败: {exc}")
        return report

    # ------------------------------------------------------------------
    def _stage_solidworks(self, plan: DesignPlan, reqs: dict[str, Any],
                          drawing: ParsedDrawing) -> StageResult:
        from .solidworks.builder import SolidWorksBuilder
        from .solidworks.com_layer import SwConnection
        out = Path(reqs["output_dir"])
        part_path = out / f"{_safe_name(plan.part_name)}.sldprt"
        result = StageResult(stage="solidworks_build", ok=False)
        conn = None
        try:
            sw_cfg = reqs.get("solidworks")
            version = sw_cfg.get("version") if isinstance(sw_cfg, dict) else None
            conn = SwConnection(version=version)
            builder = SolidWorksBuilder(conn)
            result = builder.build_part(plan, str(part_path))
            if result.ok:
                # 校验: 与计划对账
                vres = validation_mod.validate_solidworks_part(
                    builder, builder.model, plan,
                    tolerance_mm=float(reqs.get("tolerance_mm", 0.5)))
                result.validation = vres
                if not vres.consistent:
                    result.warnings.append("几何校验存在差异, 见 validation.checks")
                # 附带特征树与参数
                result.feature_tree = builder.feature_log
                result.parameters_used = builder.params_used
        except Exception as exc:  # noqa: BLE001
            result.failure_reason = f"{type(exc).__name__}: {exc}"
        finally:
            if conn is not None:
                try:
                    conn.close_all()
                except Exception:  # noqa: BLE001
                    pass
        return result

    def _stage_linked_drawing(self, part_path: str, plan: DesignPlan,
                              reqs: dict[str, Any]) -> StageResult:
        from .solidworks.drawing_link import LinkedDrawing
        from .solidworks.com_layer import SwConnection
        views = reqs.get("drawing_views") or ["front", "right", "top", "iso"]
        result = StageResult(stage="solidworks_linked_drawing", ok=False)
        conn = None
        try:
            sw_cfg = reqs.get("solidworks")
            version = sw_cfg.get("version") if isinstance(sw_cfg, dict) else None
            conn = SwConnection(version=version)
            linker = LinkedDrawing(conn)
            result = linker.create(part_path, str(Path(reqs["output_dir"])),
                                   _safe_name(plan.part_name), views=views)
        except Exception as exc:  # noqa: BLE001
            result.failure_reason = f"{type(exc).__name__}: {exc}"
        finally:
            if conn is not None:
                try:
                    conn.close_all()
                except Exception:  # noqa: BLE001
                    pass
        return result

    def _stage_autocad(self, plan: DesignPlan, reqs: dict[str, Any]) -> StageResult:
        from .autocad.acad import AutoCADSession
        from .autocad.drawer import AutoCADDrawer
        out = Path(reqs["output_dir"])
        ext = ".dxf" if str(reqs.get("autocad", {}).get("format", "dwg")).lower() == "dxf" else ".dwg"
        result = StageResult(stage="autocad_drawing", ok=False)
        try:
            cfg = reqs.get("autocad") if isinstance(reqs.get("autocad"), dict) else {}
            session = AutoCADSession(visible=bool(cfg.get("visible", True)),
                                     version=cfg.get("version"))
            drawer = AutoCADDrawer(session)
            result = drawer.draw(plan, str(out / f"{_safe_name(plan.part_name)}{ext}"),
                                 views=cfg.get("views"))
        except Exception as exc:  # noqa: BLE001
            result.failure_reason = f"{type(exc).__name__}: {exc}"
        return result


# ------------------------------------------------------------------ 工具

def _cfg(reqs: dict[str, Any], key: str) -> dict[str, Any]:
    node = reqs.get(key)
    if node is None:
        return {"build": key == "solidworks", "enabled": False, "linked_drawing": False}
    if isinstance(node, bool):
        return {"build": node, "enabled": node, "linked_drawing": node}
    return dict(node)


def _find(stages: list[StageResult], name: str) -> StageResult | None:
    for s in stages:
        if s.stage == name:
            return s
    return None


def _safe_name(name: str) -> str:
    keep = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in str(name)).strip("_")
    return keep or "part"


def _plan_hash(plan: DesignPlan) -> str:
    payload = json.dumps(plan.to_dict(), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _overall_status(report: BuildReport) -> str:
    stages = report.stages
    if report.failure_reason:
        return "failed"
    if stages and all(s.ok for s in stages):
        return "ok" if report.validation.consistent else "partial"
    if stages and any(s.ok for s in stages):
        return "partial"
    return "ok" if not report.failure_reason else "failed"


def run_request(request: dict[str, Any]) -> BuildReport:
    """便捷入口: 直接跑一个请求并返回报告。"""
    return Pipeline(request).run()
