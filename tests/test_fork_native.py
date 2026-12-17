import math
from unittest.mock import Mock

import pytest

from cadai.errors import BuildError
from cadai.models import FeatureSpec
from cadai.sector import sector_arcs, sector_extents
from cadai.solidworks import SolidWorksBuilder, features
from cadai.solidworks.drawing_link import check_outlines, view_positions
from cadai.solidworks.sketch import SketchBuilder


@pytest.mark.parametrize("outer,inner", [(54, 36), (50, 42)])
def test_arc_endpoints_and_envelope(outer, inner):
    params = dict(outer_r=outer, inner_r=inner, tip_x=3)
    sketch = Mock()
    SolidWorksBuilder(Mock())._shape_annular(sketch, params)
    assert sketch.arc_pts.call_count == 2
    assert sketch.line.call_count == 2
    for call, r, direction in zip(sketch.arc_pts.call_args_list, [outer, inner], [-1, 1]):
        cx, cy, x, y, x2, y2, sign = call.args
        assert x == pytest.approx(3)
        assert x2 == pytest.approx(3)
        assert y == pytest.approx(-y2)
        assert math.hypot(x - cx, y - cy) == pytest.approx(r)
        assert sign == direction
    xs, ys = zip(*sector_extents(params))
    assert min(xs) == 3 and max(xs) == outer
    assert max(ys) == pytest.approx(math.sqrt(outer**2 - 9))


@pytest.mark.parametrize("inner,tip", [(0, 3), (54, 3), (36, -36), (36, 40)])
def test_invalid_annulus(inner, tip):
    with pytest.raises(ValueError):
        sector_arcs(dict(outer_r=54, inner_r=inner, tip_x=tip))


def test_sector_without_flat_tips():
    params = dict(outer_r=10, inner_r=4, start_deg=45, end_deg=135)
    xs, ys = zip(*sector_extents(params))
    assert max(ys) == 10
    assert min(xs) == pytest.approx(-math.sqrt(50))


def test_stepped_boss_uses_total_height(monkeypatch):
    builder = SolidWorksBuilder(Mock())
    builder._start_sketch = Mock(return_value=Mock(name="sketch"))
    sketch = builder._start_sketch.return_value
    sketch.__enter__ = Mock()
    sketch.__exit__ = Mock(return_value=False)
    extrude = Mock()
    monkeypatch.setattr(features, "extrude_boss", extrude)
    monkeypatch.setattr(features, "rename_feature_depth", Mock())
    builder._apply_boss(FeatureSpec("boss", "boss", dict(
        position=[90, 0], height=13, diameter=29, top_diameter=24, top_height=32)))
    assert extrude.call_args.args[2] == pytest.approx(.019)
    assert extrude.call_args.kwargs["start_offset_m"] == pytest.approx(.013)


def test_cross_hole_cuts_both_directions(monkeypatch):
    model = Mock()
    monkeypatch.setattr(features, "_select_sketch_by_name", lambda *_: True)
    features.extrude_cut(model, "pin", midplane=True)
    args = model.FeatureManager.FeatureCut4.call_args.args
    assert args[0] is False
    assert args[3:5] == (1, 1)


@pytest.mark.parametrize("count", [0, 2])
def test_ambiguous_fillet_stops_before_selection(monkeypatch, count):
    builder = SolidWorksBuilder(Mock())
    monkeypatch.setattr(features, "vertical_edges", lambda model: [(3, 54, object()) for _ in range(count)])
    with pytest.raises(BuildError):
        builder._apply_fillet(FeatureSpec("rim", "fillet", {"edges": [[3, 54]], "radius": 3}), False)


def test_underdefined_sketch_is_rejected():
    model = Mock()
    model.SketchManager.ActiveSketch.GetConstrainedStatus.return_value = 2
    with pytest.raises(BuildError):
        SketchBuilder(model, fully_define=True)._define_from_origin()


def test_drawing_projection_and_overlap():
    p = view_positions(["front", "top", "right", "iso"], .42, .297, True)
    assert p["right"][0] < p["front"][0] == p["top"][0]
    assert p["top"][1] < p["front"][1] == p["right"][1]
    with pytest.raises(BuildError):
        check_outlines({"front": [1, 1, 5, 4], "iso": [4, 3, 8, 6]}, 10, 8)
    with pytest.raises(BuildError):
        check_outlines({"top": [-1, 1, 4, 2]}, 10, 8)


def test_replay_measured_fork_faces():
    import json
    import runpy
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    verify = runpy.run_path(str(root / "examples/check_fork.py"))["verify_faces"]
    data = json.loads((root / "docs/fork-verification.json").read_text("utf8"))
    verify(data["main"]["faces"])
    verify(data["chamfer"]["faces"], chamfer=True)
    with pytest.raises(RuntimeError, match="chamfer"):
        verify([f for f in data["chamfer"]["faces"] if f[0] != "Cone"], chamfer=True)
    one_side = [f for f in data["main"]["faces"] if not (abs(f[1][4]) > .99 and f[2][1] > 0)]
    with pytest.raises(RuntimeError, match="cross hole"):
        verify(one_side)


def test_optional_com_helpers_without_pywin32(monkeypatch):
    from cadai.solidworks import com_layer

    monkeypatch.setattr(com_layer, "pythoncom", None)
    monkeypatch.setattr(com_layer, "VARIANT", None)
    assert com_layer.empty_variant() is None
    assert com_layer.byref_int() == 0
