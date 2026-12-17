# sw-cad-automation

**可接入 AI 工作流的 SolidWorks + AutoCAD 自动化 skill**：输入工程图（照片/PDF/结构化 JSON）与建模要求，自动完成 视图/尺寸/公差/孔位/特征识别 → 缺失参数提示与合理假设 → SolidWorks 参数化建模 → 多视图联动工程图 → AutoCAD 2D 出图 → 一致性校验，并输出结构化报告（特征树说明、使用参数、校验结果、失败原因）。

```
请求 JSON
   │
   ├─ 1 输入校验        input_validation.py   (请求结构/文件/单位/开关/图纸数据语义)
   ├─ 2 图纸解析        drawing_parser/       (json 确定性后端 | image 视觉模型后端 | pdf 文本后端)
   ├─ 3 参数映射        param_mapper.py       (特征参数化/缺失项/假设/构建顺序/派生包络)
   ├─ 4 SolidWorks 建模  solidworks/builder.py (参数化草图+命名尺寸, 实体→切除→修饰)
   ├─ 5 联动工程图       solidworks/drawing_link.py (多视图原生关联 + PDF)
   ├─ 6 AutoCAD 出图     autocad/drawer.py     (同一设计计划的 front/top 视图+尺寸/公差)
   ├─ 7 一致性校验       validation.py         (实体/包围盒/孔位/命名尺寸回读, 跨阶段核对)
   └─ 8 报告            report.py             (report.json + summary.md)
```

## 快速开始

**图片输入会上传图纸，`--dry-run` 也会发送请求。** 请先阅读[视觉服务配置与密钥管理](docs/drawing-parser-api.md#视觉模型配置)。离线试跑可使用下方 JSON 示例。

```bash
# 1. 依赖(Windows 原生 CAD 需要 pywin32; 可选 pymupdf/requests)
pip install -e .[windows-cad]

# 2. 环境自检
python -m cadai doctor

# 3. 端到端示例(拨叉, 图纸 JSON -> SW 零件 + 联动工程图 + AutoCAD DWG + 报告)
python examples/run_fork.py

# 4. 自己的图纸: 先整理成标准 schema(或用视觉模型转), 再跑
python -m cadai schema          # 打印 schema 说明
python -m cadai run request.json --dry-run
python -m cadai run request.json
```

请求与图纸 JSON 格式见 [SKILL.md](SKILL.md)、[docs/pipeline.md](docs/pipeline.md)；
端到端示例见 [examples/](examples/)；架构见 [docs/architecture.md](docs/architecture.md)。

## 输出示例（report.json 摘要）

```jsonc
{
  "status": "ok",                       // ok | partial | failed
  "drawing":    { "...": "解析出的视图/尺寸/公差/孔位/特征" },
  "design_plan": { "parameters": {...}, "feature_tree": [...],
                   "missing": [...], "assumptions": [...] },
  "stages": [ { "stage": "solidworks_build", "ok": true,
                "artifacts": {"part": "output/fork/拨叉.sldprt"},
                "feature_tree": [{"name": "fork_rim", "kind": "annular_sector", "feature": "凸台-拉伸2"}],
                "parameters_used": {"fork_rim.R_OUTER": 54, "boss_DEPTH": 13},
                "validation": {"consistent": true, "checks": [{"name":"envelope_x", "ok":true, ...}]} } ],
  "validation": {"consistent": true, "checks": [...], "issues": []}
}
```

## 目录

```
src/cadai/
  input_validation.py      输入校验(请求级 + 图纸数据级)
  drawing_parser/          解析后端: json(确定性) / image(视觉模型适配) / pdf(文本线索)
  param_mapper.py          参数映射: 缺失参数/假设/尺寸引用/构建顺序
  solidworks/              COM 层 / 参数化草图 / 特征 / 零件+装配构建 / 联动工程图
  autocad/                 COM 层 / 2D 出图(视图+尺寸+公差)
  validation.py            模型一致性验证(包围盒/孔位/命名尺寸回读)
  report.py                报告组装(report.json + summary.md)
  pipeline.py              全流程编排(阶段级异常隔离)
  cli.py                   命令行入口
tests/                     离线测试(26 项, CI 可跑)
examples/                  拨叉端到端示例(图纸 JSON + 请求 JSON + 运行脚本)
docs/                      架构 / 流程 / 图纸解析接口
```

## 能力边界(v0.1)

- 特征: plate / annular_sector / extrude / revolve / boss / rib / hole(含横向孔与线性阵列) / slot / cutout / fillet / chamfer；草图形状: polygon / rect / circle / profile。
- 装配: 多零件插入(位姿) + 同心配合；复杂配合、Motion、钣金、曲面不在 v0.1。
- 工程图: 关联多视图(front/top/right/iso) + PDF；剖视图/标注自动落图待后续版本。
- AutoCAD: 完整版(2027 实测可用)；DWG TrueView/ObjectDBX 会被识别并报明确失败原因。

## 开源协议

MIT License —— 欢迎 PR。贡献请先跑 `python -m pytest tests`。

## SolidWorks 实机回归测试

在 Windows 安装 `pip install -e ".[windows-cad]"` 后，从仓库根目录执行 `python examples/check_solidworks.py`。该命令会连接或启动 SolidWorks，在 `output/sw-check-*/` 下生成独立零件。请在没有其他交互式建模任务时执行。创建尺寸期间临时关闭“输入尺寸值”弹窗，结束时恢复原设置。

测试板为 60 × 40 × 8 mm，中心 Ø10 mm 通孔。程序检查单实体、包围盒、孔径、孔位和理论体积。中心矩形使用宽高驱动尺寸。按名称选择草图失败时改用同名草图特征对象，若两种方式都失败则停止。最终重建返回失败时，仅对本连接新建且未保存的零件执行一次丢弃和重建，不改变几何参数。连续失败时不保存。

在 SolidWorks 2025 SP5.0 中文版上验证了该样件。通过故障注入强制草图名称选择失败及首次重建返回失败，第二次生成的模型通过几何检查，两个草图均为完全定义。此结果只覆盖该测试件。

## 拨叉实机验证

在 SolidWorks 2025 SP5.0 上完成了原生双层圆弧、台阶凸台、双向横孔、八处 R3、独立孔口倒角和 A3 四视图联动测试。运行 `python examples/check_fork.py` 可复测主件及图纸，增加 `--chamfer` 单独复测倒角。详见[实测结果、复现步骤与几何限制](docs/fork-validation.md)。
