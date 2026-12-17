"""SolidWorks recovery guards. No running CAD instance required."""
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from cadai.errors import BuildError
from cadai.models import DesignPlan
from cadai.solidworks import SolidWorksBuilder, SwConnection, features
from cadai.solidworks.com_layer import get_member


@pytest.mark.parametrize("success", [True, False])
def test_one_clean_retry_and_restore_preferences(success):
    conn = Mock()
    conn.sw.GetUserPreferenceToggle.side_effect = [True, False, True]
    first, second = Mock(), Mock()
    first.ForceRebuild3.return_value = False
    second.ForceRebuild3.return_value = success
    conn.new_part.side_effect = [first, second]
    result = SolidWorksBuilder(conn).build_part(DesignPlan(), "plate.sldprt")
    assert result.ok is success
    assert conn.new_part.call_count == 2
    conn.discard_part.assert_called_once_with(first)
    assert conn.sw.SetUserPreferenceToggle.call_args_list == [call(10, False), call(10, True)]
    if success:
        conn.save.assert_called_once_with(second, "plate.sldprt")
    else:
        conn.save.assert_not_called()


@pytest.mark.parametrize("owned,path", [(False, ""), (True, "saved.sldprt"), (True, None)])
def test_refuse_unsafe_discard(owned, path):
    conn = SwConnection()
    conn.sw = Mock()
    part = SimpleNamespace(GetTitle="Part1", GetPathName=path)
    if owned:
        conn._owned.append(part)
    with pytest.raises(BuildError):
        conn.discard_part(part)
    conn.sw.CloseDoc.assert_not_called()


@pytest.mark.parametrize("selected", [True, False])
def test_sketch_object_fallback(monkeypatch, selected):
    monkeypatch.setattr(features, "_select_sketch_by_name", lambda *_: False)
    model = Mock()
    sketch = model.FeatureByName.return_value
    sketch.GetTypeName2.return_value = "ProfileFeature"
    sketch.Select2.return_value = selected
    if selected:
        features.extrude_boss(model, "Sketch2", .008)
        model.FeatureManager.FeatureExtrusion3.assert_called_once()
    else:
        with pytest.raises(BuildError):
            features.extrude_boss(model, "Sketch2", .008)
        model.FeatureManager.FeatureExtrusion3.assert_not_called()
    model.FeatureByName.assert_called_once_with("Sketch2")


def test_dispatch_property_is_not_called():
    feature = Mock()
    feature._oleobj_ = object()
    assert get_member(SimpleNamespace(FirstFeature=feature), "FirstFeature") is feature
    feature.assert_not_called()
