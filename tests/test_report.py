# -*- coding: utf-8 -*-
"""离线测试: 图像后端的 JSON 提取与报告渲染。"""
import pytest

from cadai.drawing_parser.image_backend import ImageBackend
from cadai.errors import DrawingParseError
from cadai.models import BuildReport, StageResult, ValidationResult
from cadai.report import render_summary_md


def test_extract_plain_json():
    out = ImageBackend._extract_json('{"units": "mm"}')
    assert out["units"] == "mm"


def test_extract_fenced_json():
    out = ImageBackend._extract_json('```json\n{"units": "mm"}\n```')
    assert out["units"] == "mm"


def test_extract_json_with_prose():
    out = ImageBackend._extract_json('好的, 以下是结果: {"units": "mm"} 请查收')
    assert out["units"] == "mm"


def test_extract_invalid_raises():
    with pytest.raises(DrawingParseError):
        ImageBackend._extract_json("完全没有 JSON 的输出")


def test_summary_contains_missing_and_assumptions():
    report = BuildReport(status="partial")
    report.design_plan = {
        "part_name": "拨叉", "material": "ZQSn6-5-5", "units": "mm",
        "parameters": {"max_height": 32},
        "feature_tree": [],
        "missing": [{"param": "height", "required_by": "boss1", "question": "缺少高度"}],
        "assumptions": [{"param": "boss1.position", "value": [0, 0], "reason": "工程默认值"}],
        "notes": [],
    }
    report.stages = [StageResult(
        stage="solidworks_build", ok=True, artifacts={"part": "a.sldprt"},
        validation=ValidationResult(True, [{"name": "body_count", "ok": True, "detail": "实体数量 1"}]),
    )]
    md = render_summary_md(report)
    assert "拨叉" in md
    assert "height" in md
    assert "boss1.position" in md
    assert "solidworks_build" in md


def test_invalid_request_preserves_current_directory(tmp_path, monkeypatch):
    from cadai import run_request

    monkeypatch.chdir(tmp_path)
    existing = tmp_path / "report.json"
    existing.write_text("{}", encoding="utf8")
    assert run_request({}).status == "failed"
    assert existing.read_text("utf8") == "{}"
    assert not (tmp_path / "summary.md").exists()
