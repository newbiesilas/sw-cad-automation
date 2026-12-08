# -*- coding: utf-8 -*-
"""离线测试: 输入校验 / 图纸数据校验。"""
import json
from pathlib import Path

import pytest

from cadai.errors import InputValidationError
from cadai.input_validation import validate_request, validate_drawing_data

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _req(**overrides):
    req = {
        "input": {"type": "json", "path": str(EXAMPLES / "fork_drawing.json")},
        "requirements": {"output_dir": "out"},
    }
    req.update(overrides)
    return req


def test_valid_request_ok():
    req = validate_request(_req())
    assert req["input"]["type"] == "json"
    assert req["input"]["data"] is not None


def test_missing_input_fails():
    with pytest.raises(InputValidationError):
        validate_request({"requirements": {"output_dir": "out"}})


def test_missing_output_dir_fails():
    with pytest.raises(InputValidationError):
        validate_request({"input": {"type": "json", "data": {}},
                          "requirements": {}})


def test_image_without_path_fails():
    with pytest.raises(InputValidationError):
        validate_request(_req(input={"type": "image"}))


def test_bad_units_fails():
    with pytest.raises(InputValidationError):
        validate_request(_req(requirements={"output_dir": "out", "units": "furlong"}))


def test_bad_missing_policy_fails():
    with pytest.raises(InputValidationError):
        validate_request(_req(requirements={"output_dir": "out", "missing_params": "shout"}))


def test_inexistent_pdf_fails():
    with pytest.raises(InputValidationError):
        validate_request(_req(input={"type": "pdf", "path": "nope.pdf"}))


# ---------------------------------------------------------------- 图纸数据

def test_fork_drawing_validates():
    data = json.loads((EXAMPLES / "fork_drawing.json").read_text(encoding="utf-8"))
    d = validate_drawing_data(data)
    assert d.units == "mm"
    assert len(d.dimensions) == 13
    assert len(d.holes) == 2
    assert d.holes[0].diameter == 16.0
    assert d.holes[0].tolerance == "H7"
    assert d.title_block.material == "ZQSn6-5-5"


def test_duplicate_dimension_fails():
    data = {"dimensions": [
        {"name": "a", "kind": "linear", "value": 1},
        {"name": "a", "kind": "linear", "value": 2},
    ]}
    with pytest.raises(InputValidationError):
        validate_drawing_data(data)


def test_negative_dimension_fails():
    data = {"dimensions": [{"name": "a", "kind": "linear", "value": -5}]}
    with pytest.raises(InputValidationError):
        validate_drawing_data(data)


def test_bad_axis_fails():
    data = {"holes": [{"name": "h", "diameter": 5, "position": [1, 2], "axis": "w"}]}
    with pytest.raises(InputValidationError):
        validate_drawing_data(data)


def test_dangling_ref_warns():
    data = {"dimensions": [{"name": "a", "kind": "linear", "value": 1, "refs": ["ghost"]}]}
    d = validate_drawing_data(data)
    assert any("ghost" in w for w in d.warnings)


def test_cm_units_converted():
    data = {"units": "cm", "holes": [{"name": "h", "diameter": 1.6, "position": [9, 0]}]}
    d = validate_drawing_data(data)
    assert abs(d.holes[0].diameter - 16.0) < 1e-9
    assert abs(d.holes[0].position[0] - 90.0) < 1e-9
