---
name: sci-chart-studio
description: >-
  从论文数据表、统计结果或实验记录生成/编辑可投稿的科研数据图表（柱状图、折线图、散点图、箱线图、热图、多面板组合图）：
  先剖析源数据并建立图元-数据行级映射，再用可复用期刊样式配置出图，
  校验轴标签/单位/图例/误差线/显著性/中文标注，导出可编辑 SVG、嵌入字体 PDF 与高分辨率 PNG 并渲染真实预览。
  适用于数据图表生成、图表样式调整、标注校验、图表编辑与期刊导出适配任务；
  不适用于统计方法选择与显著性计算本身的成立性判断、实验方案设计、示意图/机制图绘制（用 sci-schematic-studio）。
  Use when the task is to generate or edit an editable scientific data chart (bar/line/scatter/box/
  heatmap/multi-panel) from source data tables, with glyph-to-data traceability, journal styling,
  annotation validation and compliant exports.
---

# sci-chart-studio：可回溯的科研数据图表生成与编辑

## 1. 用途与适用条件

本 Skill 走通「读源数据 → 出图 → 按规范调样式 → 校验标注 → 交付可编辑文件」的完整链路，
针对"画得像但不准"类失败：数值与源数据对不上、图例与系列错配、坐标轴量级/单位错误、
科学实体名称拼错、中文标注乱码成方框、多面板错位、文字被转曲无法再改、分辨率/字体不满足投稿。

**适用**：柱状图、分组柱状图、折线图、散点图、箱线图、热图、多面板组合图的生成与编辑；
样式按期刊/模板调整；标注校验；图元↔源数据双向回溯。
**不适用**：统计方法选择与显著性计算是否成立（只按材料给定的误差/显著性标注绘制并核对一致性）；
实验设计；纯示意图/机制图（无数据图元的图）。

运行环境假定：平台预装 scientific-python（Python 3 + matplotlib）、pdf-render-tool、
office-renderer、font-discovery 等（见 `environment/resources.yaml`）。本 Skill 脚本仅依赖
Python 3 标准库与 matplotlib；渲染器运行时自动探测。

## 2. 铁律（不可违反）

1. **数据即事实**：`/input/` 下实际提供的数据表是唯一数值来源；不按题目标签或先验补数；
   图上每个图元必须能回到源数据的具体列与行号。
2. **先剖析、后画图**：绘图前用 `data_profile.py` 剖析源表，确认列名、类型、缺失、量级，
   并把绘图用到的每个字段登记进 `data_map.json`。
3. **图例只来自数据**：图例项 = 数据表真实系列/分类，颜色数 = 分类数；任何冲突立即报错而不是静默忽略。
4. **可编辑优先**：SVG 保留真实文字（不转曲），PDF 嵌入字体（Type 42）；编辑任务修改规格/脚本后重跑，
   不在位图上涂改。
5. **诚实交付**：缺列、空值、量级异常、字体缺失、导出失败分别记录；部分完成写清边界；
   不伪造软件状态、统计结论或数据。

## 3. 运行目录约定（Harbor 执行时）

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与 output_contract，**先读**；记录 case_id 与全部契约字段 |
| `/input/` 其余文件 | 源数据表（CSV/TSV）、论文 PDF、既有图稿（编辑任务） |
| `/skills/weekly-skill/` | 本 Skill（scripts/、styles/、references/、examples/） |
| `/app/work/` | 中间件：data_profile.json、data_map.json、chart_spec.json、报告 |
| `/app/output/` | 交付：可编辑 SVG、PDF/PNG 导出件、真实预览、mapping/provenance/changes、result.json |

脚本均接受显式路径参数，不依赖固定绝对路径，本地可用任意目录调试。

## 4. 标准工作流（七个阶段）

### 阶段 0：读输入、定契约
读 `/input/case.json`：记录 `case_id`、output_contract 全部字段、要求的图型/面板数/导出参数
（格式、尺寸、分辨率、色彩、是否多面板）。**先交最小完整链路，再迭代**（预算 64 请求/900 秒）。
立即运行 `workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint"` 建立 partial 脚手架；
中间不重复调用。主产物、报告和预览齐备后，在交付阶段用 `--stage enhanced` 统一登记一次。

### 阶段 1：源数据剖析与字段登记
```bash
python3 /skills/weekly-skill/scripts/data_profile.py \
  --data /input/<源数据表.csv> --report /app/work/data_profile.json
# 规划具体图型后，必须再带绘图上下文复跑一次，读取重复键/缺失类别/聚合建议：
python3 /skills/weekly-skill/scripts/data_profile.py \
  --data /input/<源数据表.csv> --report /app/work/data_profile.plot.json \
  --chart grouped_bar --x dose --y response --series cell_line --error sem \
  --expected-categories 0,10,100
```
确认：列名与案例要求的字段一一对应（**科学实体名称逐字符核对源表，不凭记忆拼写**）、数值列类型、
缺失值、量级（跨 3 个数量级以上需在图中用对数轴或科学记数并注明）。
然后手工编写 `/app/work/data_map.json`（schema 见 references/spec-schema.md）：
绘图字段 → 源文件/列名/单位/数据行范围/版本；误差线与显著性列单独登记；样本量 n 登记。

### 阶段 2：图型与样式规划
按 references/chart-type-guide.md 选图型（比较→柱/箱线；趋势→折线；相关→散点；
分布→箱线/小提琴；矩阵→热图；多结果→多面板）。样式不写死在代码里：
从 `styles/` 选预设（`default` / `journal_single_column` 85 mm / `journal_double_column` 178 mm），
在 chart_spec.json 中按需覆盖——同一预设可复用到所有面板，保证字号/线宽/配色一致。

### 阶段 3：生成图表（含行级映射）
```bash
python3 /skills/weekly-skill/scripts/chart_build.py \
  --spec /app/work/chart_spec.json --data-dir /input \
  --out-prefix /app/output/figure
```
输出 `figure.svg`（文字可编辑）、`figure.pdf`（字体嵌入）、`figure.png`（默认 600 dpi）与
**`figure.mapping.json`**：每个面板每个系列 → 图例名、颜色、x/y 列、**源数据行号列表**、
误差列、显著性标记——支持从图元回溯到行、从行定位到图元。数据更新后重跑同一命令即同步重绘。
 **重复 `(x,series)`、重复 x 点或热图 cell 不得静默丢弃**：柱状/箱线/热图/折线默认按 `mean`
 聚合、散点默认逐平行样成点（`keep`），mapping 保留全部来源行、replicates 与 `figure_note`，
 并记 warning 说明所采用的方法；显式设置面板 `aggregate`（mean/sum/median/min/max/first 或
 `keep`）覆盖默认。先用带上下文的 `data_profile.py` 取得有依据的建议（如 n=3 且 SEM 列一致时
 mean；要看分布改散点）。图注必须如实写聚合方法与误差列含义。
 平行样逐行误差值不一致时取**所给误差的最大值**（保守、不低估不确定度）并在 mapping 记录，
 不自行计算新统计量（统计方法不属本题范围），也不因误差不同而拒绝出图。

### 阶段 4：标注校验
```bash
python3 /skills/weekly-skill/scripts/annotate_check.py \
  --spec /app/work/chart_spec.json --data-dir /input \
  --mapping /app/output/figure.mapping.json \
  --report /app/output/annotation_report.json
```
六类检查点（references/annotation-checklist.md）：科学实体名称与源表一致、轴标签含单位且量级正确、
图例-系列一一对应、误差线/显著性列存在且与声明含义一致、样本量与图注一致、
中文标签有可用 CJK 字体（无则警告乱码风险并给出回退方案）、标签过长/遮挡预警。

### 阶段 5：导出合规检查与真实预览
```bash
python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/figure.svg --out-prefix /app/output/figure \
  --formats pdf,png --dpi 600 --font "Arial" \
  --target-width-mm 178 --report /app/output/export_report.json
pdftoppm -png -r 150 -singlefile /app/output/figure.pdf /app/output/preview_figure
```
检查项见 references/export-compliance.md（良构、文字未转曲、字体、线宽≥0.5 pt、栏宽、DPI）。
渲染器探测链 rsvg-convert → inkscape → cairosvg → LibreOffice → pdftoppm；**全部不可用时如实记录
export_failed 并保留 SVG 源文件，不伪造导出件或预览**。导出先写临时目录、核验后原子替换；
只接受本次非空产物，检查 PDF/PNG magic、PNG 像素/DPI 与 PDF 字体嵌入，旧文件不计入。

### 阶段 6：溯源与变更记录
`/app/output/` 下写 `provenance.json`（图元 → 字段/行号 → 源文件版本，聚合 figure.mapping.json 与
data_map.json）；编辑任务另写 `changes.json`（修改前后、依据、确认人）。

### 编辑任务的未编辑部件不变式

按 `references/edit-operations.md` 提供 base/edited spec 与显式 ops，运行 `scripts/edit_check.py`。
除声明目标外，所有对象的文本、几何、样式、source_id、来源、数据引用和未知字段哈希必须不变；
提供前后 SVG 时逐 XML 图元核验。未声明修改、增删或不支持操作 exit 2；edit_report 失败不得标 completed。

### 阶段 7：交付 result.json
`/app/output/result.json` 含 `case_id` 与 output_contract **全部原始字段**；模板见
references/result-contract.md：`status`（completed/partial/failed）+ `limits`、`files`、`sources`
（含数据版本）、`uncertainty`；`checks` 由脚本从真实报告派生，不手工转录。
主产物完成后统一登记一次；`enhanced` 自动登记 `/app/output` 下实际产物，work 中额外交付文件在同一命令以 `--file` 补充：
`python3 /skills/weekly-skill/scripts/workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage enhanced --report /app/work/checkpoint_registered.json`。
最后只运行一次合并终检：
`python3 /skills/weekly-skill/scripts/make_result.py --case /input/case.json --output-dir /app/output --work-dir /app/work --status completed --source table1.csv`。
该命令自动继承登记的 result.json、派生 `checks`，写出最终结果并运行一次 `result_check.py`，报告写 `/app/output/result_check.json`；
非零退出码阻止交付，无需再单独运行门禁。其他语义字段用 `--set FIELD=JSON` 补充，证据不足时改 `--status partial --limits "..."`。
缺失摘要字段会从真实报告补全；声明与报告矛盾、真实必需报告缺失或失败仍阻断。
本题报告族由 `references/result-check-config.json` 配置为 annotation/export。
构建/标注/导出脚本支持 `--strict-layout`；越界、缺字形、文本裁切、图例不一致和重叠写入
`delivery_errors`，严格模式 exit 2，result_check 始终禁止其标 completed；普通美学建议仍为 warning。
每次构建写 `<out>.fingerprint.json`，覆盖 spec/ledger、样式、字体、源数据/图片原始字节、构建器
与渲染器版本；Matplotlib 固定 hashsalt、去除墙钟日期，导出报告记录实际渲染器版本和交付指纹。

## 5. 输入输出速查

| 项 | 内容 |
|-|-|
| 输入 | `/input/case.json`、task.md、CSV/TSV 数据表、论文 PDF、（编辑任务的）既有 SVG/PDF/位图 |
| 中间件 | data_profile.json、data_map.json、chart_spec.json |
| 输出 | figure.svg/.pdf/.png、figure.mapping.json、annotation_report.json、export_report.json、preview_*.png、provenance.json、changes.json、result.json |

## 6. 异常处理

| 异常 | 处置 |
|-|-|
| 数据缺列/列名与案例要求不符 | 不猜测映射；data_map 标注缺失列，result.json `status=partial` 并说明 |
| 数值列含空值/非数值 | data_profile 报告具体行号；绘图跳过空值并在 mapping 中记录 skipped_rows |
| 量级异常（跨 ≥3 个数量级） | 提示并采用对数轴或科学记数，轴标签注明；在 uncertainty 中说明 |
| 标签过长/类别过多 | annotate_check 预警；旋转刻度标签或缩短（保持与源表一致的缩写并记录） |
| 字体缺失 | font-discovery/fc-list 查同族替代并记录；SVG 保留原字体声明 |
| 中文标签无 CJK 字体 | 警告乱码风险；用可用 CJK 字体（如 Noto Sans CJK/WenQuanYi）或经确认改英文标注，二选一必记录 |
| CJK 标签字体回退（自动） | chart_build.py 检测标签/数据中的 CJK 字符后，按 Noto Sans CJK SC/JP → Source Han Sans → WenQuanYi → SimHei → Microsoft YaHei 顺序把可用字体置于 `font.family` 候选列表前部并关闭 unicode minus；全部不可用时记录 `cjk_font_missing` 警告 |
| 显著性/误差声明与数据冲突 | 以源数据列为准；冲突写 uncertainty，不静默改图 |
| 无可用渲染器 | 交付 SVG + 报告 export_failed；不输出伪装位图 |
| 预算紧张 | 先交单面板最小完整链路，再扩多面板与精修样式 |

## 7. 最小调用示例

`examples/minimal/`：**合成示例**（明确标注，非正式案例），含虚构数据表、data_map、双面板
chart_spec 与完整命令序列、预期产物清单与异常自测方法。首次使用先跑通示例验证环境。

## 8. 维护信息

- 版本 1.2.0（2026-12，重复键忠实默认聚合，解除出图死锁）。依赖：Python ≥3.8 标准库 + matplotlib。
  v1.2：`chart_build.py` 的重复键处理由"必须显式 aggregate，否则报错"改为**忠实默认**——
  柱/箱线/热图/折线默认 `mean`、散点默认逐平行样成点，mapping 始终保留全部来源行并记 warning；
  显式 `aggregate`（含 `keep`）覆盖默认。平行样逐行误差值不同不再拒绝出图，改取所给误差最大值
  并在 `data_quality.error_reconciliation` 记录，不自行计算新统计量。修复 12-02 严格性加码引入的
  不可解死锁（实测六种聚合方式全部硬失败）。`references/result-contract.md` 的 `checks` 模板字段
  改为与 `result_check.py` 实际要求一致（`n_errors`/`n_warnings`/`export.renderer` 嵌套路径），
  消除 Agent 照文档填写仍被阻断、被迫降级 partial 的问题。
- 版本 1.1.0（2026-12，CJK 图表字体回退与字体探测修复版）。
  v1.1：chart_build.py 自动 CJK 字体回退（含 cjk_font_missing 警告）；export_check.py 全量读取
  fc-list 输出，fc-list 失败记 cannot verify。
- 版本 1.0.0（2026-11，Playground 周赛提交版）。
- 复用：styles/ 期刊预设、annotation-checklist、export 预设可直接搬到其他绘图任务。
- 已知边界：统计方法选择不在范围内；箱线图按源数据原始行计算，样本量过小（n<3）时提示改散点；
  热图色阶默认线性，发散色阶需在 spec 显式声明中心值。
