import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from cadai import run_request
from cadai.models import DesignPlan, FeatureSpec, StageResult, ValidationResult
from cadai.pipeline import Pipeline
from cadai.solidworks.com_layer import SwConnection
from cadai.validation import cross_stage_consistency, plan_hash, validate_solidworks_part


def test_close_only_owned_documents():
    conn = SwConnection()
    conn.sw = Mock()
    conn.sw.NewDocument.side_effect = [
        SimpleNamespace(GetTitle=lambda: "part"),
        SimpleNamespace(GetTitle=""),
        SimpleNamespace(GetTitle="drawing"),
    ]
    for _ in range(3):
        conn.new_part("template")
    conn.close_all()
    conn.close_all()
    conn.sw.CloseAllDocuments.assert_not_called()
    assert conn.sw.CloseDoc.call_args_list == [call("drawing"), call("part")]


@pytest.fixture
def request_data(tmp_path):
    path = Path(__file__).parents[1] / "examples/fork_drawing.json"
    return {"input": {"type": "json", "path": str(path)},
            "requirements": {"output_dir": str(tmp_path), "solidworks": True, "autocad": True}}


@pytest.mark.parametrize("sw,acad,consistent,status", [
    (False, False, True, "failed"),
    (True, False, True, "partial"),
    (False, True, True, "partial"),
    (True, True, False, "partial"),
    (True, True, True, "ok"),
])
def test_pipeline_status(request_data, monkeypatch, sw, acad, consistent, status):
    stage = StageResult("solidworks_build", sw, artifacts={"part": "part.sldprt"},
                        validation=ValidationResult(consistent))
    monkeypatch.setattr(Pipeline, "_stage_solidworks", Mock(return_value=stage))
    link = Mock(return_value=StageResult("linked", True))
    monkeypatch.setattr(Pipeline, "_stage_linked_drawing", link)
    monkeypatch.setattr(Pipeline, "_stage_autocad", Mock(return_value=StageResult("acad", acad)))
    report = run_request(request_data)
    assert link.called == sw
    assert report.status == status
    assert report.validation.consistent == (status == "ok")


def test_summary_write_error(request_data, tmp_path):
    request_data["requirements"].update(dry_run=True, output_dir=str(tmp_path / "file"))
    (tmp_path / "file").touch()
    report = run_request(request_data)
    assert report.status == "failed"
    assert "报告写入失败" in report.failure_reason


@pytest.mark.parametrize("tol", [-1, True, float("inf"), float("nan"), "0.5"])
def test_invalid_tolerance(request_data, tol):
    request_data["requirements"].update(tolerance_mm=tol, dry_run=True)
    assert "tolerance_mm" in run_request(request_data).failure_reason


def test_plan_change_detected():
    plan = DesignPlan(parameters={"length": 5})
    plan.parameters["__plan_hash"] = plan_hash(plan)
    assert cross_stage_consistency([], plan).consistent
    plan.parameters["length"] = 10
    assert not cross_stage_consistency([], plan).consistent


def face(params):
    return SimpleNamespace(GetSurface=lambda: SimpleNamespace(IsCylinder=True, CylinderParams=params))


@pytest.mark.parametrize("axis,vector", [("x", [-1, 0, 0]), ("y", [0, 1, 0]), ("z", [0, 0, -1])])
def test_axis_and_diameter(axis, vector):
    holes = [FeatureSpec("A", "hole", {"axis": axis, "diameter": 8, "position": [1, 2, 3]})]
    body = Mock()
    body.GetVolume.return_value = 0.001
    builder = SimpleNamespace(iter_bodies=lambda: [body], bbox_mm=lambda: None,
                              feature_tree=lambda: ["Extrude"])
    for direction, radius, ok in [(vector, .004, True), (vector, .0044, False), ([1, 1, 0], .004, False)]:
        body.GetFaces.return_value = [face([.001, .002, .003, *direction, radius])]
        result = validate_solidworks_part(builder, None, DesignPlan(feature_tree=holes))
        assert result.consistent is ok
        json.dumps(result.to_dict())


def test_pattern_reads_faces_once_and_flags_missing_hole():
    hole = FeatureSpec("A", "hole", {"diameter": 8, "position": [0, 0],
                                     "pattern": {"count": 3, "spacing": 10}})
    body = Mock()
    body.GetVolume.return_value = 0.001
    body.GetFaces.return_value = [face([x, 0, 0, 0, 0, 1, .004]) for x in [0, .01]]
    builder = SimpleNamespace(iter_bodies=lambda: [body], bbox_mm=lambda: None,
                              feature_tree=lambda: ["Extrude"])
    result = validate_solidworks_part(builder, None, DesignPlan(feature_tree=[hole]))
    body.GetFaces.assert_called_once()
    assert [issue["name"] for issue in result.issues] == ["hole_A_2"]


def test_cli_all_stages_failed(request_data, tmp_path, monkeypatch, capsys):
    from cadai.cli import main

    path = tmp_path / "request.json"
    path.write_text(json.dumps(request_data), encoding="utf8")
    for name in ("_stage_solidworks", "_stage_autocad"):
        monkeypatch.setattr(Pipeline, name, Mock(return_value=StageResult(name, False)))
    assert main(["run", str(path)]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "failed"
