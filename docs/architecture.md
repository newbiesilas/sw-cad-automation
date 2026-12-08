# 架构

## 模块依赖(单向)

```
cli.py ─► pipeline.py ─┬─► input_validation ─► errors / models
                       ├─► drawing_parser ──► input_validation / models
                       ├─► param_mapper ────► models
                       ├─► solidworks/* ────► errors(COM 层零外部依赖)
                       ├─► autocad/* ───────► errors
                       ├─► validation ──────► models
                       └─► report ──────────► models
```

- 纯 Python 部分（解析/映射/校验/报告）不依赖任何 CAD，可在 CI/Linux 跑全部测试。
- CAD 部分只在 Windows + pywin32 下激活；连接失败 → `CadBackendUnavailable`，**不阻断**其它阶段。

## 数据流

```
dict(request) ──validate_request──► 规范化请求
     │ parse_drawing
     ▼
ParsedDrawing(views/dimensions/holes/tolerances/features/title_block/confidence)
     │ map_to_plan
     ▼
DesignPlan(parameters + feature_tree[FeatureSpec] + missing + assumptions + notes)
     ├─► SolidWorksBuilder.build_part ──► 零件 + 特征日志 + 参数回读
     ├─► LinkedDrawing.create ──────────► 关联多视图 .slddrw + PDF
     ├─► AutoCADDrawer.draw ────────────► DWG/DXF
     ▼
StageResult[] ──validation──► BuildReport ──report.write──► report.json + summary.md
```

## 设计决策

1. **单一数据源**: SolidWorks 工程图与 AutoCAD DWG 都从同一个 `DesignPlan` 生成；
   SW 工程图视图直接引用零件文件（原生关联），实现"多视图联动画图"。
2. **确定性优先**: 视觉模型只负责"看图填表"，填出的 JSON 走 `validate_drawing_data`
   确定性校验；任何下游阶段都不信任未校验数据。
3. **缺失参数显式化**: 每类特征声明必需/可选/默认参数（`param_mapper.FEATURE_SCHEMA`）；
   缺失项按 `missing_params` 策略进入报告或中断；假设一律记录理由。
4. **阶段隔离**: pipeline 每个阶段 try/except 独立，单个 CAD 软件缺失/失败只影响该阶段，
   报告始终产出（`status=partial/failed` + `failure_reason`）。
5. **参数化可编辑**: 草图关键尺寸用 `AddDimension2` + 命名（`R_OUTER`、`D_bore`、`TIP_X`、
   特征深度 `_DEPTH`），在 SW 界面可直接双击修改；`read_named_dimension` 支持回读对账。

## 扩展点

- 新特征: `param_mapper.FEATURE_SCHEMA` 增加条目 + `builder._apply` 增加分支。
- 新图纸后端: 实现 `drawing_parser.base.ParserBackend.parse()` 并在 `BACKENDS` 注册。
- 新校验: `validation.validate_solidworks_part` 里追加 `_add(...)` 检查项。
