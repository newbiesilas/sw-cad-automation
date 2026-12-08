# SKILL: sw-cad-automation

可接入 AI 工作流的 SolidWorks + AutoCAD 自动化技能：把**工程图 + 建模要求**自动变成**参数化 CAD 模型 / 联动多视图工程图 / 2D 出图 / 校验报告**。

## 适用任务

- 给一张工程图(照片 / PDF / 结构化 JSON)+ 建模要求 → 出 SolidWorks 参数化零件、简单装配、联动工程图、AutoCAD 2D 图
- 需要"识别视图、尺寸、公差、孔位、特征与关键结构"→ 缺失参数提示 / 合理假设 → 建模 → 输出"特征树说明 + 使用参数 + 校验结果 + 失败原因"

## 工作流

1. **输入校验** (`input_validation.py`)：请求结构、文件存在性、单位、开关取值、图纸数据语义（重名/负值/引用悬空/孔轴非法）——不合格立即报 `InputValidationError`。
2. **图纸解析** (`drawing_parser/`)：
   - `json` 后端：标准图纸 JSON schema（视觉模型/人工整理后输入），确定性校验；
   - `image` 后端：调 OpenAI 兼容视觉模型转 schema JSON 再校验（需 `vision` 配置）；
   - `pdf` 后端：提取尺寸文本线索（低置信度）。
3. **参数映射** (`param_mapper.py`)：特征参数化、尺寸名引用解析、缺失参数收集（`missing_params=error` 直接失败；`warn` 进报告）、工程默认值假设（`assumptions`）、构建顺序规范化（实体→切除→修饰）、包络/总高派生量。
4. **SolidWorks 建模** (`solidworks/builder.py`)：plate/annular_sector/boss/rib/hole/slot/fillet/chamfer/revolve/extrude；草图带**命名驱动尺寸**（R_OUTER、D_XXX、TIP_X、特征深度 `_DEPTH`），可在 SW 界面直接改参。
5. **多视图联动工程图** (`solidworks/drawing_link.py`)：front/top/right/iso 视图直接引用零件（原生关联，模型改动视图同步更新），输出 `.slddrw` + PDF。
6. **AutoCAD 出图** (`autocad/`)：同一 DesignPlan 生成 front/top 视图 + 尺寸/公差（Ø/H7/R 标注文本），输出 DWG/DXF —— 与 SW 零件单一数据源联动。
7. **一致性校验** (`validation.py`)：实体数/体积、包围盒 vs 设计包络、孔位圆柱面回读、命名尺寸回读；跨阶段核对。
8. **报告** (`report.py`)：`report.json` + `summary.md`（特征树、参数表、缺失、假设、失败原因）。

## 请求格式

```jsonc
{
  "input": {"type": "json|image|pdf", "path": "...",  // json 也可直接给 "data": {...}
            "vision": {"base_url": "...", "api_key": "...", "model": "gpt-4o"}},
  "requirements": {
    "output_dir": "output/xxx",
    "units": "mm",
    "missing_params": "warn|error",
    "assumptions": "allow|forbid",
    "solidworks": {"build": true, "linked_drawing": true, "version": 2025},
    "autocad": {"enabled": true, "format": "dwg|dxf", "views": ["front", "top"]},
    "dry_run": false,
    "tolerance_mm": 0.5
  }
}
```

图纸 JSON schema：`python -m cadai schema` 或 `src/cadai/drawing_parser/image_backend.py`。

## 运行

```bash
pip install -e .            # 或 pip install .[windows-cad]
python -m cadai run request.json [--dry-run]
python -m cadai doctor      # 环境自检(SW/AutoCAD/pywin32)
python examples/run_fork.py # 拨叉端到端示例
```

## 说明与限制

- Windows 原生 CAD 需 `pywin32`；无 CAD 或 CI 环境用 `--dry-run`（只出设计计划与报告）。
- 装配支持：插入多个零件（可带位姿）+ 同心配合（`build_assembly`）；复杂配合/motion 不在 v0.1 范围。
- AutoCAD 需完整版（DWG TrueView/ObjectDBX 会被识别并给出明确失败原因）。
- 识别置信度低的 PDF 自动解析会写入 `drawing.warnings` 与 `confidence`，重要尺寸建议由视觉模型转 json 后再建模。
