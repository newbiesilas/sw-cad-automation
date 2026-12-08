# -*- coding: utf-8 -*-
"""离线测试: 参数映射与流水线 dry-run。"""
import json
from pathlib import Path

import pytest

from cadai.errors import MissingParameterError
from cadai.input_validation import validate_drawing_data
from cadai.param_mapper import map_to_plan
from cadai.pipeline import run_request

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _fork_drawing():
    data = json.loads((EXAMPLES / "fork_drawing.json").read_text(encoding="utf-8"))
    return validate_drawing_data(data)


def test_fork_plan_feature_order():
    plan = map_to_plan(_fork_drawing(), {"missing_params": "warn", "assumptions": "allow"})
    kinds = [f.kind for f in plan.feature_tree]
    # 实体 -> 切除 -> 修饰
    assert kinds.index("hole") > max(kinds.index(k) for k in ("plate", "annular_sector", "boss"))
    assert kinds.index("fillet") > kinds.index("hole")
    assert "bore" in [f.name for f in plan.feature_tree]
    assert "pin" in [f.name for f in plan.feature_tree]


def test_fork_plan_parameters():
    plan = map_to_plan(_fork_drawing(), {"missing_params": "warn", "assumptions": "allow"})
    assert plan.parameters["max_height"] == 32
    env = plan.parameters["envelope_xy"]
    assert env["x"][0] <= 3.0 and env["x"][1] >= 104.5
    # 拨叉图纸参数齐全: 无缺失
    assert plan.missing == []


def test_missing_param_reported():
    data = {"features": [{"name": "b1", "kind": "boss",
                          "params": {"diameter": 20, "position": [0, 0]}}]}
    plan = map_to_plan(validate_drawing_data(data),
                       {"missing_params": "warn", "assumptions": "forbid"})
    assert any(m["param"] == "height" for m in plan.missing)


def test_missing_param_error_policy():
    data = {"features": [{"name": "b1", "kind": "boss",
                          "params": {"diameter": 20, "position": [0, 0]}}]}
    with pytest.raises(MissingParameterError):
        map_to_plan(validate_drawing_data(data),
                    {"missing_params": "error", "assumptions": "forbid"})


def test_dimension_reference_resolved():
    data = {
        "dimensions": [{"name": "d_bore", "kind": "diameter", "value": 16}],
        "holes": [{"name": "bore", "diameter": 16, "position": [90, 0]}],
        "features": [{"name": "boss1", "kind": "boss",
                      "params": {"diameter": "d_bore", "height": 13, "position": [90, 0]}}],
    }
    plan = map_to_plan(validate_drawing_data(data),
                       {"missing_params": "warn", "assumptions": "allow"})
    boss = next(f for f in plan.feature_tree if f.name == "boss1")
    assert boss.params["diameter"] == 16.0


def test_hole_outside_envelope_warns():
    data = {
        "features": [{"name": "p1", "kind": "boss",
                      "params": {"diameter": 20, "height": 5, "position": [0, 0]}}],
        "holes": [{"name": "far", "diameter": 4, "position": [500, 0]}],
    }
    plan = map_to_plan(validate_drawing_data(data),
                       {"missing_params": "warn", "assumptions": "allow"})
    assert any("包络" in n for n in plan.notes)


# ---------------------------------------------------------------- dry-run

def test_dry_run_pipeline(tmp_path):
    req = {
        "input": {"type": "json", "path": str(EXAMPLES / "fork_drawing.json")},
        "requirements": {"output_dir": str(tmp_path), "dry_run": True,
                         "solidworks": False, "autocad": False},
    }
    report = run_request(req)
    assert report.status in ("ok", "partial")
    assert report.design_plan["parameters"]["max_height"] == 32
    assert not report.stages
    assert (tmp_path / "report.json").exists()
    assert (tmp_path / "summary.md").exists()


def test_bad_input_report_not_exception():
    report = run_request({"requirements": {"output_dir": "out"}})
    assert report.status == "failed"
    assert report.failure_reason
