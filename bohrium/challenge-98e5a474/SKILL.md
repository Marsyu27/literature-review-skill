---
name: sci-schematic-studio
description: >-
  从论文、实验记录、数据表等来源材料生成或编辑可复用科研示意图（机制图、结构关系图、流程图、数据图表）：
  先做实体-关系-数据抽取并登记来源，再生成真正可编辑的分层 SVG 源文件与图例-数据映射，
  最后按期刊参数导出 PDF/PNG 并做合规检查与真实渲染预览。
  适用于科研示意图、机制图、信号通路图、实验流程图、示意图编辑、图表重绘与期刊导出适配任务；
  不适用于统计方法选择、海报版式设计、艺术插画美化、论文正文写作。
  Use when the task is to generate or edit an editable scientific schematic, mechanism diagram,
  flowchart, or data chart from source materials, with traceable entities, consistent legends,
  and journal-compliant exports.
---

# sci-schematic-studio：可追溯的科研示意图生成与编辑

## 1. 用途与适用条件

本 Skill 把「来源材料 → 可核对实体关系 → 可编辑图稿 → 合规导出件」走通为一条可复核的链路。
它解决四类高频失败：(a) 实体画错（抑制画成激活、上下游颠倒、包含画成并列）；
(b) 图中出现来源材料中不存在的基因名、浓度、时间点或单位；
(c) 图例/颜色映射与数据表不一致；(d) 只交付位图、文字不可选、图层不可拆、导出不合规。

**适用**：机制图、信号通路图、结构关系图、实验/分析流程图、由实际数据驱动的图表，以及对这类图稿的编辑。
**不适用**：统计数值计算与统计方法选择；海报、封面等版式设计；艺术插画与图像美化；论文正文与综述写作。

运行环境假定：平台已预装 scientific-python（Python 3 + matplotlib）、pdf-text-tool、pdf-render-tool、
office-renderer、font-discovery 等工具（见 `environment/resources.yaml`）。本 Skill 的全部脚本只依赖
Python 3 标准库与 matplotlib，渲染器在运行时自动探测（见第 6 节）。

## 2. 铁律（不可违反）

1. **来源即事实**：实际输入文件（`/input/case.json`、`task.md`、随案例提供的论文 PDF、数据表）是唯一事实依据。
   不依据题目标签或先验知识补造任何实体、数值、单位或关系；材料未提及的内容不得入图。
2. **先登记、后画图**：任何元素入图前必须先在台账 `ledger.json` 中登记来源定位（文件、页码、章节、原文摘录）。
3. **可编辑优先**：图稿源文件为分层 SVG，文字必须是真实 `<text>` 元素（可选取、可改字），分组对应实体层级；
   编辑任务必须修改源文件/规格而非覆盖位图。
4. **诚实交付**：材料缺失、描述矛盾、无法判断、运行失败分别标注；部分完成要说明边界；
   不伪造软件状态、渲染结果或科学数据。
5. **正式案例不可预制**：本 Skill 不携带任何正式案例的答案；所有输出在运行时从实际输入生成。

## 3. 运行目录约定（Harbor 执行时）

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与输出契约（output_contract），**先读它们** |
| `/input/` 下其余文件 | 来源材料：论文 PDF、数据表、草图等，按案例实际提供 |
| `/skills/weekly-skill/` | 本 Skill 安装位置（scripts/、references/、examples/） |
| `/app/work/` | 中间产物：台账、图稿规格、中间 SVG |
| `/app/output/` | 最终交付：可编辑源文件、导出件、预览、溯源记录、`result.json` |

本地或调试时可用任意目录替代，脚本均接受显式路径参数，不依赖固定绝对路径。

## 4. 标准工作流（七个阶段）

### 阶段 0：读输入、定契约
1. 读 `/input/case.json`：记录 `case_id`，列出 `output_contract` 要求的**全部字段**；确认案例要求的图型、
   目标导出格式/尺寸/分辨率、编辑对象（若是编辑任务）。
2. 读 `task.md` 与材料清单；用 pdf-text-tool 抽取论文文本，用 pdf-render-tool 查看原图版式。
3. 在 `/app/work/` 建工作目录。**先保存一份能跑通的最小交付，再迭代改进**（运行预算有限）。

### 阶段 1：实体-关系-数据抽取（台账）
用脚本初始化并校验台账（schema 见 `references/figure-spec-schema.md`）：

```bash
python3 /skills/weekly-skill/scripts/ledger.py validate \
  --ledger /app/work/ledger.json --report /app/work/ledger_report.json
```

`ledger.json` 手工编写（JSON），内容来自材料：
- `entities[]`：每个科学实体（基因、蛋白、代谢物、细胞、仪器、步骤……）含 `id/name/type/source{file,page,section,quote}`。
- `relations[]`：实体间关系，含 `from/to/kind/direction/source`。`kind` 只允许受控词表：
  `activate | inhibit | bind | translocate | indirect | contains | flow | parallel`（语义见 `references/entity-relation-grammar.md`）。
- `data[]`：入图数值（数值、单位、条件、来源定位）。
- `constraints[]`：图面约束（目标期刊栏宽、子图编号、配色要求、编辑范围等）。
- `uncertainties[]`：材料含糊或缺失之处及处置方式。

**校验必须通过**：关系端点都在实体表中；方向与材料一致；无法定位来源的条目不得进入图稿。

### 阶段 2：图稿规划
按 `references/entity-relation-grammar.md` 的图形语法把台账翻译成布局：
- 包含→嵌套分区/泳道；并列→同层对齐；上下游/因果→箭头方向=信息流向；时序→左到右或上到下。
- 箭头语义：激活=三角箭头；抑制=T 形端头；结合=圆点；转运=虚线+开放箭头；间接作用=虚线。
- 先写 `figure_spec.json`（节点/边/分区/图例/子图标签），每个节点与边带 `source_id` 回指台账。
- 图例只解释图中真实出现的符号与颜色；颜色数与分类数一致。

### 阶段 3：生成可编辑源文件（示意图）
```bash
python3 /skills/weekly-skill/scripts/svg_schematic.py \
  --spec /app/work/figure_spec.json \
  --out /app/output/figure_editable.svg \
  --font "Arial, Helvetica, sans-serif"
```
输出分层 SVG：`layer-panels / layer-lanes / layer-nodes / layer-edges / layer-legend`，
每个实体一个 `<g id="node-...">`，含真实 `<text>` 与 `data-source` 溯源属性。
**编辑任务**：读取既有 SVG 或规格，仅修改受影响的节点/边/文本，保留其余图层与溯源属性，并在变更记录中说明。

### 阶段 4：数据图表（如图型要求）
```bash
python3 /skills/weekly-skill/scripts/chart_from_data.py \
  --spec /app/work/chart_spec.json --data /input/<实际数据表> \
  --out-prefix /app/output/chart
```
图例项**只能**来自数据表的真实系列/分类；输出 `chart.svg`（可编辑文字）、`chart.pdf`、`chart.png`
与 `chart.mapping.json`（图例项→数据列→颜色→来源文件）。改数据后重跑同一命令即可同步更新图。

### 阶段 5：导出与合规检查
```bash
python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/figure_editable.svg \
  --out-prefix /app/output/figure \
  --formats pdf,png --dpi 300 --font "Arial" \
  --report /app/output/export_report.json
```
检查项（细则见 `references/export-compliance.md`）：SVG 良构、文字为真实文本元素、字体可用/已嵌入、
线宽≥0.5 pt、尺寸与目标栏宽一致、导出 PDF/PNG 成功。渲染器按 `rsvg-convert → inkscape → cairosvg →
LibreOffice(office-renderer)` 顺序探测；PDF→PNG 用 pdf-render-tool（pdftoppm）。
**没有任何渲染器可用时**：保留 SVG 源文件，在 `export_report.json` 与 `result.json` 中如实写明导出失败原因，
不得伪造导出件。

### 阶段 6：溯源、变更与预览
在 `/app/output/` 写：
- `provenance.json`：图面元素 id → 台账条目 → 来源定位（文件/页/章节/摘录）；图表另附 `chart.mapping.json`。
- `changes.json`：编辑任务的前后对照（改了哪些元素、依据哪条来源、谁/何时确认）；生成任务记录关键决策。
- `preview_*.png / preview_*.pdf`：由导出件真实渲染的预览（PDF 经 pdftoppm 转 PNG），供人工快速核图。

### 阶段 7：交付 result.json
`/app/output/result.json` 必须包含 `case_id` 与案例 `output_contract` 列出的**全部原始字段**（字段名原样保留），
建议结构见 `references/result-contract.md`：
- `status`：`completed | partial | failed`，并配 `limits` 说明边界；
- `files`：交付文件相对路径清单（源文件、导出件、预览、报告）；
- `sources`：材料清单与版本（文件名、页码范围）；
- `uncertainty`：未决问题与置信度；
- `checks`：台账校验、导出检查的通过/警告摘要。

## 5. 输入输出速查

| 项 | 内容 |
|-|-|
| 输入 | `/input/case.json`、`task.md`、论文 PDF、数据表、（编辑任务的）既有 SVG/位图 |
| 中间件 | `ledger.json`、`figure_spec.json`、`chart_spec.json`（均可人工复查） |
| 输出 | 分层 SVG 源文件；PDF/PNG 导出件；真实渲染预览；`provenance.json`、`changes.json`、`export_report.json`、`result.json` |

## 6. 异常处理

| 异常 | 处置 |
|-|-|
| 来源材料缺失或无法解析 | 台账 `uncertainties[]` 登记；`result.json.status=partial`，说明缺失项与影响 |
| 材料描述相互矛盾 | 两处来源都登记，图中采用可核验的一处并在图注/变更记录中标注；无法裁决则 `partial` |
| 数据与图例要求不符 | 以数据表为准重生成图例；若案例指定图例与数据冲突，在 `uncertainty` 中说明取舍 |
| 指定字体缺失 | 用 font-discovery/`fc-list` 查可用字体，换同族替代并记录在 `export_report.json`；SVG 内保留原字体声明 |
| 无可用 SVG 渲染器 | 交付 SVG 源文件，导出件标记 `failed` 并写明探测过的渲染器；不输出伪装的位图 |
| 关系方向无法从材料确定 | 用 `indirect` 虚线并在台账标注不确定；禁止猜成激活/抑制 |
| 运行预算紧张 | 先交最小完整链路（台账→SVG→一次导出→result.json），再逐步完善 |

## 7. 最小调用示例

`examples/minimal/` 给出一个**合成示例**（明确标注为示例，非正式案例）：一份示例 `case.mock.json`、
台账与图稿规格，以及从抽取到导出的完整命令序列与预期产物清单。首次使用请先跑通该示例验证环境。

## 8. 维护信息

- 版本：1.0.0（2026-11，Playground 周赛提交版）。脚本仅依赖 Python ≥3.8 标准库与 matplotlib。
- 复用：受控关系词表、导出检查清单、图例-数据映射规范均可直接搬到其他绘图任务。
- 已知边界：自动布局只做对齐/避让的浅层检查，复杂通路图仍需人工微调坐标；统计图表的统计方法选择不在范围内。
