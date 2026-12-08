# 流程与请求格式

## 请求 JSON

```jsonc
{
  "input": {
    "type": "json",                    // json | image | pdf | auto
    "path": "examples/fork_drawing.json",   // json 也可用 "data": {...} 直接内联
    "vision": {                         // 仅 image 后端需要
      "base_url": "https://api.openai.com/v1",
      "api_key": "sk-...", "model": "gpt-4o"
    }
  },
  "requirements": {
    "output_dir": "output/fork",        // 必填
    "units": "mm",
    "part_name": "拨叉",                // 可覆盖标题栏
    "missing_params": "warn",           // warn | error(缺参数即失败)
    "assumptions": "allow",             // allow | forbid
    "tolerance_mm": 0.6,                // 校验容差
    "dry_run": false,                   // true=只出设计计划与报告, 不启动 CAD
    "solidworks": {"build": true, "linked_drawing": true, "version": 2025},
    "autocad": {"enabled": true, "format": "dwg", "views": ["front", "top"],
                "visible": true, "version": null},
    "drawing_views": ["front", "right", "top", "iso"]
  }
}
```

## 阶段与失败语义

| 阶段 | 失败时 | 影响 |
|---|---|---|
| input_validation | `InputValidationError` → status=failed | 中止 |
| drawing_parsing | `DrawingParseError` → status=failed | 中止 |
| parameter_mapping | `MissingParameterError`(仅 error 策略) | 中止; warn 策略则列 missing[] 继续 |
| solidworks_build / linked_drawing / autocad_drawing | `BuildError`/其它异常 → 该阶段 `ok=false` + `failure_reason` | 其它阶段继续, 总体 status=partial/failed |
| validation | 差异项进 `checks[]`/`issues[]`, `consistent=false` | status=partial |

**异常处理原则**: 每个阶段独立 try/except；任何未预期异常都记录 `type: message` 到该阶段的
`failure_reason`，报告始终落盘（`report.json` + `summary.md`）。

## 一致性校验项(validation.py)

- `body_count` / `volume_positive` / `feature_tree`
- `envelope_x / x_max / y / y_max / max_height`：SW 包围盒 vs 设计计划包络(容差 `tolerance_mm`)
- `hole_<name>`：按半径找圆柱面并核对轴线穿过图纸孔位
- 跨阶段: 每个 stage 的 ok 与失败原因

## 报告字段

- `drawing`: 解析结果(视图/尺寸/公差/孔位/特征 + confidence + warnings)
- `design_plan`: 参数表 + 特征树(构建顺序) + missing + assumptions + notes
- `stages[].feature_tree`: 每个特征名/类型/对应 SW 特征名/耗时
- `stages[].parameters_used`: 实际写入的命名尺寸与数值
- `validation`: 总体与分阶段校验
- `failure_reason` / `logs`: 失败原因与关键日志

## 运行示例

```bash
python -m cadai doctor                    # 环境自检
python -m cadai run examples/fork_request.json --dry-run
python -m cadai run examples/fork_request.json
python examples/run_fork.py --no-autocad  # 只跑 SolidWorks 部分
```
