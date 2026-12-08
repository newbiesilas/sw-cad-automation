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

请求内 `input.vision` 节点（或环境变量 `CADAI_VISION_BASE_URL/API_KEY/MODEL`）：

```json
{"base_url": "https://api.openai.com/v1", "api_key": "sk-...", "model": "gpt-4o",
 "prompt_extra": "额外领域要求(追加到系统提示)"}
```

## 校验规则（validate_drawing_data）

- 视图/尺寸/孔/特征重名 → 拒绝；尺寸负值 → 拒绝；`axis` 非法 → 拒绝。
- 尺寸/公差引用悬空对象 → `warnings`。
- 单位换算: `cm×10, m×1000, inch×25.4`。
