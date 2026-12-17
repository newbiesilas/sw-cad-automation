import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from cadai import run_request
from cadai.drawing_parser import parse_drawing
from cadai.errors import DrawingParseError


@pytest.fixture
def vision(tmp_path, monkeypatch):
    path = tmp_path / "sample.png"
    path.write_bytes(b"test")
    monkeypatch.setenv("CADAI_VISION_BASE_URL", "https://example.org/v1/")
    monkeypatch.setenv("CADAI_VISION_API_KEY", "env-secret")
    monkeypatch.setenv("CADAI_VISION_MODEL", "default")
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    req = {"input": {"type": "auto", "path": str(path)},
           "requirements": {"output_dir": str(tmp_path), "dry_run": True}}
    return req, post


@pytest.mark.parametrize("kind", ["image", "auto"])
def test_vision_config(vision, kind):
    req, post = vision
    req["input"]["type"] = kind
    cfg = {"model": "custom", "prompt_extra": "read tolerances"}
    if kind == "image":
        cfg.update(base_url="http://127.0.0.1:8000/v1", api_key="inline-secret")
    req["input"]["vision"] = cfg
    content = (Path(__file__).parents[1] / "examples/fork_drawing.json").read_text("utf8")
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"choices": [{"message": {"content": content}}]}
    assert parse_drawing(req).meta["backend"] == "image"
    args, kw = post.call_args
    assert args == (cfg.get("base_url", "https://example.org/v1") + "/chat/completions",)
    assert kw["headers"]["Authorization"] == "Bearer " + cfg.get("api_key", "env-secret")
    assert kw["allow_redirects"] is False
    assert kw["json"]["model"] == "custom"
    assert "read tolerances" in kw["json"]["messages"][0]["content"]
    assert "secret" not in json.dumps(kw["json"])


@pytest.mark.parametrize("cfg", [
    [], {"base_url": "https://other.example/v1"},
    {"api_key": "bad\nkey"},
    {"api_key": "key", "base_url": "http://example.org"},
    {"api_key": "key", "base_url": "https://user:pass@example.org"},
    {"api_key": "key", "base_url": "https://example.org?key=foo"},
])
def test_reject_before_upload(vision, cfg):
    req, post = vision
    req["input"]["vision"] = cfg
    with pytest.raises(DrawingParseError):
        parse_drawing(req)
    post.assert_not_called()


@pytest.mark.parametrize("status", [301, 401, 403, 429, 500, 200, None])
def test_error_reports(vision, status, tmp_path):
    req, post = vision
    post.return_value.status_code = status
    post.return_value.text = "env-secret"
    post.return_value.json.return_value = {"choices": []}
    if status is None:
        post.side_effect = requests.Timeout("env-secret")
    report = run_request(req)
    assert report.status == "failed"
    assert ("超时" if status is None else "响应" if status == 200 else str(status)) in report.failure_reason
    for name in ("report.json", "summary.md"):
        assert "env-secret" not in (tmp_path / name).read_text("utf8")
