# -*- coding: utf-8 -*-
"""图像后端: 调用可插拔视觉模型(OpenAI 兼容接口), 输出标准图纸 JSON 再走确定性校验。

配置示例（环境密钥仅用于 CADAI_VISION_BASE_URL，详见 docs/drawing-parser-api.md）:
  {
    "vision": {
      "model": "gpt-4o",
      "prompt_extra": "..."           # 追加到系统提示的领域要求
    }
  }
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..errors import DrawingParseError
from ..input_validation import validate_drawing_data
from ..models import ParsedDrawing

from .base import ParserBackend

_SYSTEM_PROMPT = """你是机械制图解析器。输出必须是合法 JSON, 结构如下(单位 mm, 除单位外不要任何多余文字):

{
  "units": "mm",
  "title_block": {"part_name": "", "material": "", "quantity": 1, "scale": "1:1", "drawing_no": ""},
  "views": [{"name": "main", "projection": "front|top|right|left|section|aux|iso", "notes": ""}],
  "dimensions": [
    {"name": "唯一名", "kind": "linear|diameter|radius|angle|depth|thickness",
     "value": 12.5, "refs": ["特征名"], "text": "图纸原文", "tol_upper": 0.02, "tol_lower": 0.0}
  ],
  "holes": [
    {"name": "孔名", "diameter": 8.0, "position": [x, y] 或 [x, y, z], "thru": true,
     "axis": "x|y|z", "tolerance": "H7", "thread": "M8", "depth": 0,
     "pattern": {"type": "linear", "count": 4, "spacing": 25.0}}
  ],
  "tolerances": [
    {"name": "公差名", "kind": "dimension|frame", "applies_to": "特征/孔/尺寸名",
     "value": "H7" 或 0.025, "symbol": "perpendicularity|position|concentricity|runout|...", "datum": "A"}
  ],
  "features": [
    {"name": "特征名", "kind": "plate|boss|hole|slot|rib|fillet|chamfer|annular_sector|revolve|cutout|extrude",
     "view": "视图名", "params": {"...": 值}}
  ],
  "confidence": 0.9,
  "warnings": ["无法确定的内容"]
}

规则:
1. 认不出的尺寸/孔/特征不要编造; 放到 warnings。
2. 半径标注 R 用 kind=radius; 直径 Ø 用 kind=diameter。
3. 形位公差框写进 tolerances, symbol 用英文小写, datum 写基准字母。
4. 主视图的孔位置 position 用 [x, y], 横向孔用 [x, y, z] 并给出 axis。
5. 所有数值必须是数字, 单位统一换算到 mm。
"""


class ImageBackend(ParserBackend):
    name = "image"
    confidence = 0.85

    def __init__(self, vision_cfg: dict[str, Any] | None = None):
        self.cfg = dict(vision_cfg or {})

    def parse(self, source: Any) -> ParsedDrawing:
        path = Path(source)
        if not path.exists():
            raise DrawingParseError(f"图纸图像不存在: {path}")
        data = self._ask_vision_model(path)
        drawing = validate_drawing_data(data)
        drawing.meta["backend"] = self.name
        drawing.confidence = float(drawing.meta.pop("_raw_confidence", drawing.confidence))
        return drawing

    # ------------------------------------------------------------------
    def _ask_vision_model(self, path: Path) -> dict[str, Any]:
        trusted_url = os.environ.get("CADAI_VISION_BASE_URL", "").rstrip("/")
        base_url = self.cfg.get("base_url") or trusted_url
        api_key = self.cfg.get("api_key") or os.environ.get("CADAI_VISION_API_KEY")
        model = self.cfg.get("model") or os.environ.get("CADAI_VISION_MODEL")
        if not all(isinstance(v, str) and v.strip() for v in (base_url, api_key, model)):
            raise DrawingParseError(
                "图像解析需要视觉模型配置",
                hints=[
                    "在请求里提供 vision 节点(base_url/api_key/model)",
                    "或设置环境变量 CADAI_VISION_BASE_URL / CADAI_VISION_API_KEY / CADAI_VISION_MODEL",
                    "或先用任意视觉模型把图纸整理成 json, 走 input.type=json",
                ],
            )
        base_url = base_url.rstrip("/")
        if not self.cfg.get("api_key") and base_url != trusted_url:
            raise DrawingParseError("使用环境密钥时，服务地址必须与 CADAI_VISION_BASE_URL 一致")
        try:
            url = urlsplit(base_url)
            _ = url.port  # 校验端口格式与范围
        except ValueError:
            raise DrawingParseError("视觉模型服务地址无效") from None
        local_http = url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
        if (not url.hostname or url.username is not None or "?" in base_url or "#" in base_url
                or "\\" in base_url or any(c.isspace() for c in base_url)
                or (url.scheme != "https" and not local_http)):
            raise DrawingParseError("服务地址须为 HTTPS 或本机 HTTP，不能包含凭证、查询参数或片段")
        if not api_key.isascii() or not api_key.isprintable() or any(c.isspace() for c in api_key):
            raise DrawingParseError("视觉模型 API Key 格式无效")
        try:
            import requests  # 可选依赖
        except ImportError:
            raise DrawingParseError("图像解析需要 requests, 请 pip install requests") from None

        mime = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".bmp": "image/bmp",
        }.get(path.suffix.lower(), "image/png")
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT + "\n" + str(self.cfg.get("prompt_extra", ""))},
                {"role": "user", "content": [
                    {"type": "text", "text": "请解析这张工程图并输出 JSON。"},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                ]},
            ],
            "temperature": 0.0,
        }
        try:
            resp = requests.post(
                f"{base_url}/chat/completions", json=payload,
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=180, allow_redirects=False,
            )
        except requests.Timeout:
            raise DrawingParseError("视觉模型请求超时") from None
        except requests.RequestException:
            raise DrawingParseError("视觉模型连接失败，请检查服务地址和网络") from None
        if resp.status_code != 200:
            hint = {
                401: "，请检查 API Key", 403: "，请检查模型访问权限",
                429: "，请检查额度或稍后重试",
            }.get(resp.status_code, "")
            raise DrawingParseError(f"视觉模型请求失败 HTTP {resp.status_code}{hint}")
        try:
            content = resp.json()["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise TypeError
        except (ValueError, KeyError, IndexError, TypeError):
            raise DrawingParseError("视觉模型响应缺少有效的消息文本") from None
        return self._extract_json(content)

    @staticmethod
    def _extract_json(content: str) -> dict[str, Any]:
        """容忍模型输出被 ```json 包裹。"""
        text = content.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
            text = text.strip()
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise DrawingParseError("视觉模型输出不含 JSON 对象")
        try:
            data = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise DrawingParseError(f"视觉模型 JSON 无法解析: {exc}") from exc
        if not isinstance(data, dict):
            raise DrawingParseError("视觉模型输出顶层不是对象")
        return data
