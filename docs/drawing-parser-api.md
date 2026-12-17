# 图纸解析接口

`drawing_parser.parse_drawing(request)` 按 `input.type` 路由，统一输出 `ParsedDrawing`。

## 后端

| type | 说明 | 依赖 | confidence |
|---|---|---|---|
| `json` | 标准 schema 直接解析 + 语义校验（AI 工作流主入口） | 无 | 1.0 |
| `image` | 调用 OpenAI 兼容视觉模型输出 schema JSON，再走 json 校验 | requests + vision 配置 | 0.85 |
| `pdf` | 提取文本中的尺寸线索（R/Ø/°/±） | pymupdf 或 pypdf | 0.4 |
| `auto` | 按扩展名选择 image/pdf/json | — | — |

## 标准图纸 JSON schema

```jsonc
{
  "units": "mm",                       // mm | cm | m | inch(统一换算到 mm)
  "title_block": {"part_name": "拨叉", "material": "ZQSn6-5-5", "quantity": 1,
                  "scale": "1:1", "drawing_no": ""},
  "views": [{"name": "main", "projection": "front|top|right|left|section|aux|iso", "notes": ""}],
  "dimensions": [
    {"name": "center_distance", "kind": "linear|diameter|radius|angle|depth|thickness",
     "value": 90, "refs": ["A", "bore"], "text": "图纸原文",
     "tol_upper": 0.018, "tol_lower": 0}
  ],
  "holes": [
    {"name": "bore", "diameter": 16, "position": [90, 0] /* 横向孔 [x,y,z] */,
     "thru": true, "axis": "x|y|z", "depth": 0, "tolerance": "H7", "thread": "M8",
     "pattern": {"type": "linear", "count": 4, "spacing": 25, "direction": [1,0,0]}}
  ],
  "tolerances": [
    {"name": "bore_perp", "kind": "dimension|frame", "applies_to": "bore",
     "value": "H7" /* 或 0.025 */, "symbol": "perpendicularity|position|...", "datum": "A"}
  ],
  "features": [
    {"name": "fork_rim", "kind": "plate|annular_sector|extrude|revolve|boss|rib|hole|slot|cutout|fillet|chamfer",
     "view": "main",
     "params": {"height": 3, "center": [0,0], "outer_r": 54, "inner_r": 36,
                "start_deg": 86.8, "end_deg": -86.8, "tip_x": 3}}
  ],
  "confidence": 0.95,
  "warnings": ["识别不确定的内容"]
}
```

- `dimensions[].value` 可直接被特征参数引用：`"params": {"diameter": "d_bore"}` 自动解析数值。
- 孔位 `position` 与主视图坐标系一致；`axis=z` 为垂直于主视图的通孔，`x/y` 为横向孔（第三个坐标是孔中心高度）。
- `annular_sector`：圆弧中心 + 内外半径 + 起止角度；`tip_x` 表示端面为竖直平面（距中心的 X 偏移）。

## 视觉模型配置

本工具在本地运行，没有用户登录、会话或刷新令牌。JSON 和 PDF 后端在本地解析。图片（包括 auto 识别出的图片）会上传至配置的视觉服务，**即使指定了 `--dry-run`**。请先确认图纸允许外发。如需离线运行，请使用结构化 JSON。

安装 `pip install -e ".[vision]"`，通过本机环境或密钥管理工具注入以下变量。

| 变量 | 用途 |
| --- | --- |
| `CADAI_VISION_BASE_URL` | 可信服务根地址，如 `https://api.openai.com/v1` |
| `CADAI_VISION_API_KEY` | 服务颁发的 API Key，请勿提交至版本库 |
| `CADAI_VISION_MODEL` | 默认模型，可用 `input.vision.model` 覆盖 |

请求示例（地址和密钥均来自环境）。

```json
{
  "input": {"type": "image", "path": "part.png",
            "vision": {"model": "gpt-4o", "prompt_extra": "注意孔径公差"}},
  "requirements": {"output_dir": "output/part", "dry_run": true}
}
```

1. `parse_drawing` 将 `input.vision` 传给 `ImageBackend`。非空的请求字段优先。使用环境密钥时必须设置环境地址，请求地址若有填写，去除末尾斜杠后必须与环境地址完全一致。旧请求若只在 JSON 中指定地址，请将该地址移至环境变量。
2. 兼容显式 `input.vision.api_key` 和 `base_url`，此时请自行确认目标可信。仅接受 HTTPS，允许 localhost、127.0.0.1、[::1] 使用 HTTP。禁止自动重定向。
3. 每次向 `{base_url}/chat/completions` 发起 POST，使用 `Authorization: Bearer <API Key>`。请求体包含模型、提示词和 Base64 图片。应用不签发、刷新或缓存令牌，轮换密钥后请更新运行环境。
4. 服务返回的消息文本经 JSON 提取和图纸校验后进入建模流程。HTTP 错误只报告状态码和排查提示，不附原始响应体。401 请检查密钥，403 请检查权限，429 请检查配额。报告可能包含解析出的图纸数据，请按图纸密级保管。

## 校验规则（validate_drawing_data）

- 视图/尺寸/孔/特征重名 → 拒绝；尺寸负值 → 拒绝；`axis` 非法 → 拒绝。
- 尺寸/公差引用悬空对象 → `warnings`。
- 单位换算: `cm×10, m×1000, inch×25.4`。
