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
   开始时仅建立一次诚实 partial 脚手架，中间不按阶段重复登记：
   `python3 /skills/weekly-skill/scripts/workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint; enhancement in progress"`。
   主产物、报告和预览齐备后在交付阶段统一登记一次。

### 阶段 1：实体-关系-数据抽取（台账）
用脚本初始化并校验台账（schema 见 `references/figure-spec-schema.md`）：

```bash
python3 /skills/weekly-skill/scripts/ledger.py validate \
  --ledger /app/work/ledger.json --report /app/work/ledger_report.json
```

`ledger.json` 手工编写（JSON），内容来自材料：
- `entities[]`：每个科学实体（基因、蛋白、代谢物、细胞、仪器、步骤……）含 `id/name/type/source{file,page,section,quote}`。
- `relations[]`：实体间关系，含 `from/to/kind/direction/source`。`kind` 只允许受控词表：
  `activate | inhibit | bind | translocate | indirect | contains | flow | parallel`。
  **词表唯一来源为 `references/relation-kinds.json`，校验器与构建器启动时共同加载**（可用 `--vocab` 覆盖）；
  语义与绘制规则见 `references/entity-relation-grammar.md`。`parallel` 默认"同层并列、无连线"，
  需要显式连接时在 spec 边设 `route: "double"` 画双实线。
- `data[]`：入图数值（数值、单位、条件、来源定位）。
- `constraints[]`：图面约束（目标期刊栏宽、子图编号、配色要求、编辑范围等）。
- `uncertainties[]`：材料含糊或缺失之处及处置方式。

**校验必须通过**：关系端点都在实体表中；方向与材料一致；无法定位来源的条目不得进入图稿。
实体 display 名与图中简称不同时，把简称登记进别名表（实体条目 `aliases` 或台账顶层
`aliases: {"E1": [...]}`）；入图的每个数值在 `data[]` 中登记（后述交叉校验强制核对）。

### 阶段 2：图稿规划
按 `references/entity-relation-grammar.md` 的图形语法把台账翻译成布局：
- 包含→嵌套分区/泳道；并列→同层对齐；上下游/因果→箭头方向=信息流向；时序→左到右或上到下。
- 箭头语义：激活=三角箭头；抑制=T 形端头；结合=圆点；转运=虚线+开放箭头；间接作用=虚线。
- 节点较多或坐标难以稳定规划时，使用可选粗排：spec 设 `"layout": {"mode": "auto"}`
  或构建命令加 `--auto-layout`，只提供泳道与关系即可按拓扑分层（源→汇）+ 泳道分行自动布点；
  Agent 只调局部。`--auto-fix` 自动应用 QA 安全修复（clamp 入画布、移入泳道、启用 avoid_nodes）。
- 先写 `figure_spec.json`（节点/边/分区/图例/子图标签），每个节点与边带 `source_id` 回指台账。
  构建时自动执行 `layout_qa()`：节点/图例越界（附 clamp 建议坐标）、边穿无关节点、
  边标签碰撞、泳道分组不一致都会进入 warnings；穿越或标签碰撞的边设 `"avoid_nodes": true`
  让构建器自动绕行/偏移（references/figure-spec-schema.md「几何版面 QA」）。
- 图例只解释图中真实出现的符号与颜色；颜色数与分类数一致。`layout_qa()` 自动比对
  图例与实际 edge kinds、节点 fill/stroke，缺项/冗余项均警告；彩色边的箭头端头自动同色。
- **规格写完后必须做语义交叉校验**（不是可选项）：

```bash
python3 /skills/weekly-skill/scripts/ledger.py validate \
  --ledger /app/work/ledger.json --spec /app/work/figure_spec.json \
  --report /app/work/spec_report.json
```

  强制规则（详见 references/figure-spec-schema.md）：spec 边的 kind 与台账关系一致、
  端点实体经节点 source_id 回指一致、节点 label 与实体 name/别名一致、
  节点标签中的数值都在台账 data[] 中。任一违反以 exit 2 阻止交付。

### 阶段 3：生成可编辑源文件（示意图）
```bash
python3 /skills/weekly-skill/scripts/svg_schematic.py \
  --spec /app/work/figure_spec.json \
  --out /app/output/figure_editable.svg \
  --font "Arial, Helvetica, sans-serif"
```
输出分层 SVG：`layer-panels / layer-lanes / layer-nodes / layer-edges / layer-legend`，
每个实体一个 `<g id="node-...">`，含真实 `<text>` 与 `data-source` 溯源属性。
构建完成后打印并写入可复现性指纹（默认 `<out>.fingerprint.json`，可用 `--fingerprint-out` 指定）：
`sha256(规范化 spec JSON) + 构建器版本`，同一 spec 重跑指纹必须一致。
**编辑任务**：读取既有 SVG 或规格，仅修改受影响的节点/边/文本，保留其余图层与溯源属性，并在变更记录中说明。

### 阶段 4：数据图表（如图型要求）
```bash
python3 /skills/weekly-skill/scripts/chart_from_data.py \
  --spec /app/work/chart_spec.json --data /input/<实际数据表> \
  --out-prefix /app/output/chart
```
图例项**只能**来自数据表的真实系列/分类；输出 `chart.svg`（可编辑文字）、`chart.pdf`、`chart.png`
与 `chart.mapping.json`（图例项→数据列→颜色→来源文件）。改数据后重跑同一命令即可同步更新图。
检测到 CJK 标签时自动按优先序配置可用 CJK 字体并关闭 unicode minus；无 CJK 字体时记录
`cjk_font_missing` 警告，不得只报主字体缺失就导出方框字。
图表构建同样输出 `<out-prefix>.fingerprint.json`：哈希覆盖规范化 chart spec、**CSV 原始字节**
与构建器版本，并写入 `chart.mapping.json` 的 `fingerprint` 字段。
**数据完整性**：重复 `(x, series)` 键默认报错，必须显式选择 `aggregate`（mean/sum/median/min/max/first）；
`categories` 声明的期望类别缺失、某系列缺类别、多余 y 列被忽略均有明确警告并写入 mapping 的
`data_quality`，杜绝"图看起来对但少了数据"。

### 阶段 5：导出与合规检查

**导出前必须用最终 spec 再跑一次交叉校验**（图表/布局调整后 spec 可能已变化）：

```bash
python3 /skills/weekly-skill/scripts/ledger.py validate \
  --ledger /app/work/ledger.json --spec /app/work/figure_spec.json \
  --report /app/work/spec_report.json
```

`spec_report.json` 存在 `errors`（exit 2）时**禁止导出与交付**，先修 spec 或台账；
阶段 7 由 `make_result.py` 从该报告派生 `checks.spec` 摘要；报告本体仍完整保留交付。

```bash
python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/figure_editable.svg \
  --out-prefix /app/output/figure \
  --ledger /app/work/ledger.json --font "Arial" \
  --report /app/output/export_report.json
```
检查项（细则见 `references/export-compliance.md`）：SVG 良构、文字为真实文本元素、字体可用/已嵌入、
线宽≥0.5 pt、尺寸与目标栏宽一致、导出 PDF/PNG 成功。`--ledger` 自动读取 constraints[] 中
`kind=export` 的栏宽 mm、DPI 与格式（显式 CLI 参数优先），无需 Agent 手动转录。渲染器按
`rsvg-convert → inkscape → cairosvg →
LibreOffice(office-renderer)` 顺序探测；PDF→PNG 用 pdf-render-tool（pdftoppm）。
**没有任何渲染器可用时**：保留 SVG 源文件，在 `export_report.json` 与 `result.json` 中如实写明导出失败原因，
不得伪造导出件。导出件先写入临时目录，全部核验后原子替换：仅接受本次生成的非空文件，
检查 PDF/PNG magic、PNG 实际像素与 pHYs DPI、PDF 字体存在及嵌入（pdffonts 缺失记 cannot verify）；
既有旧文件不计入本次产物。

### 阶段 6：溯源、变更与预览
在 `/app/output/` 写：
- `provenance.json`：图面元素 id → 台账条目 → 来源定位（文件/页/章节/摘录）；图表另附 `chart.mapping.json`。
- `changes.json`：编辑任务的前后对照（改了哪些元素、依据哪条来源、谁/何时确认）；生成任务记录关键决策。
- `preview_*.png / preview_*.pdf`：由导出件真实渲染的预览（PDF 经 pdftoppm 转 PNG），供人工快速核图。

### 编辑任务的未编辑部件不变式

按 `references/edit-operations.md` 提供 base/edited spec 与显式 ops，运行 `scripts/edit_check.py`。
除声明目标外，所有对象的文本、几何、样式、source_id、来源、数据引用和未知字段哈希必须不变；
提供前后 SVG 时逐 XML 图元核验。未声明修改、增删或不支持操作 exit 2；edit_report 失败不得标 completed。

### 阶段 7：交付 result.json
`/app/output/result.json` 必须包含 `case_id` 与案例 `output_contract` 列出的**全部原始字段**（字段名原样保留），
建议结构见 `references/result-contract.md`：
- `status`：`completed | partial | failed`，并配 `limits` 说明边界；
- `files`：交付文件相对路径清单（源文件、导出件、预览、报告）；
- `sources`：材料清单与版本（文件名、页码范围）；
- `uncertainty`：未决问题与置信度；
- `checks`：台账校验、**spec 交叉校验（`spec_report.json` 原样摘要）**、导出检查的通过/警告摘要，
  以及 **`reproducible`**（每个图稿/图表的指纹、spec/data 哈希、构建器版本与指纹文件路径）。
  三段真实报告缺一不可，`spec_report.json` 本体须含 `valid`、`errors`、`warnings` 与 `vocabulary`；
  `result.json.checks` 不再手工转录，统一由 `scripts/make_result.py` 从真实报告与指纹文件派生。
  `result_check.py` 会核对已声明值及 `reproducible` 指纹与真实文件一致。

**主产物完成后统一登记一次，最后运行一次合并终检**（非零退出码即阻止交付）：

```bash
python3 /skills/weekly-skill/scripts/workflow_checkpoint.py \
  --case /input/case.json --work-dir /app/work --output-dir /app/output \
  --stage enhanced --report /app/work/checkpoint_registered.json
# enhanced 自动登记 output 下实际产物；work 中额外文件在同一命令以 --file 补充
python3 /skills/weekly-skill/scripts/make_result.py \
  --case /input/case.json --output-dir /app/output --work-dir /app/work \
  --status completed --source paper.pdf
# 自动继承登记内容、派生 checks，并运行一次 result_check.py；无需再单独调用门禁
# 其他 output_contract 语义字段用 --set FIELD=JSON 填写
```

`result_check.py` 为九题共用的配置驱动实现；本题报告族由 `references/result-check-config.json`
定义为 ledger/spec/export 并要求 reproducible。它核验：案例 `output_contract` 必需字段齐全、`case_id` 一致、`files`
声明的每个文件真实存在、`completed` 直接依据实际 ledger/spec/export 报告判定
（以工作目录中的最终报告为准，输出副本不一致即报错）、`partial/failed` 必须有 `limits`。
`checks` 缺字段或缺条目会从真实报告派生，不再阻断；已声明值与报告矛盾仍阻断。
门禁未通过时修正 result.json 或补齐产物后重跑，不得绕过。
构建器与检查器均支持 `--strict-layout`：越界、缺字形、文本裁切、图例与图面不一致、元素重叠
写入 `delivery_errors` 并在严格模式提前 exit 2；result_check **始终**禁止这些问题标 completed，
即使不传 flag。普通配色、间距、无字形证据的字体替换保持 warning。
每次构建写 `<out>.fingerprint.json`，覆盖 spec/ledger、样式/布局、字体、源数据与图片原始字节、
构建器版本及渲染器版本；SVG ID 使用稳定 sha256，禁用进程随机 hash()。导出报告另写 delivery_fingerprint，
绑定输入 SVG、实际渲染器/版本与导出参数。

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

- 版本：1.7.0（2026-12，完整可复现指纹版）。脚本仅依赖 Python ≥3.8 标准库与 matplotlib。
  v1.7.0：稳定 sha256 ID；完整输入/环境指纹与导出交付指纹。
  v1.6.4：共享 delivery_policy.py 与 --strict-layout；交付级问题始终禁止 completed。
  v1.6.3：临时目录导出+原子发布，校验本次产物、magic、PNG 像素/DPI、PDF 字体嵌入。
  v1.6.3：临时目录导出+原子发布，校验本次产物、magic、PNG 像素/DPI、PDF 字体嵌入。
  v1.6.2：result_check.py 抽为九题共用校验器，references/result-check-config.json 配置各题报告族。
  v1.6.2：result_check.py 抽为九题共用校验器，references/result-check-config.json 配置各题报告族。
  v1.6.1：补齐合成 case.mock.json；统一 title 为底部图注；箭头端头按边色生成 marker 变体；
  v1.6.1：补齐合成 case.mock.json；统一 title 为底部图注；箭头端头按边色生成 marker 变体；
  layout_qa 核验图例与图面符号/颜色；export_check `--ledger` 自动应用 export 约束。
  v1.6.0：可选拓扑分层+泳道分行自动布局、layout_qa `--auto-fix`、CJK/拉丁超宽断行与尺寸建议；
  v1.6.0：可选拓扑分层+泳道分行自动布局、layout_qa `--auto-fix`、CJK/拉丁超宽断行与尺寸建议；
  图表重复键默认报错（须显式 aggregate）、缺失类别与忽略 y 列警告。
  v1.5.0：SVG 与图表构建器输出 sha256 指纹（规范化 spec、图表另含 CSV 原始字节、构建器版本）；
  v1.5.0：SVG 与图表构建器输出 sha256 指纹（规范化 spec、图表另含 CSV 原始字节、构建器版本）；
  `result.json.checks.reproducible` 记录并由 `result_check.py` 强制核对。
  v1.4.0：新增 `result_check.py`，核验 output_contract 必需字段、文件真实存在、
  v1.4.0：新增 `result_check.py`，核验 output_contract 必需字段、文件真实存在、
  status/checks 与实际报告一致；非零退出码阻止交付。
  v1.3.3：阶段 2 末尾与阶段 5 导出前均强制 `ledger.py validate --spec`，
  v1.3.3：阶段 2 末尾与阶段 5 导出前均强制 `ledger.py validate --spec`，
  `spec_report.json` 原样写入 `result.json.checks.spec`，有 error 时禁止导出交付。
  v1.3.2：`chart_from_data.py` 检测标签/数据中的 CJK 字符，按优先序配置可用 CJK 字体，
  v1.3.2：`chart_from_data.py` 检测标签/数据中的 CJK 字符，按优先序配置可用 CJK 字体，
  设置 `axes.unicode_minus=False`，无 CJK 字体时记录 `cjk_font_missing` 警告。
  v1.3.1：`export_check.py` 的 fc-list 探测改为读取全量 stdout（不再截断 400 字符），
  fc-list 本身失败时记录 `warn: cannot verify`；修复此前环境字体误报。
  v1.3：新增 `layout_qa()`（画布越界 clamp 建议、边穿节点、边标签碰撞、泳道分组一致性），
  边级 `avoid_nodes` 自动绕行与标签法线偏移。
  v1.3：新增 `layout_qa()`（画布越界 clamp 建议、边穿节点、边标签碰撞、泳道分组一致性），
  边级 `avoid_nodes` 自动绕行与标签法线偏移。
  v1.2：`--spec` 交叉校验升级为强制语义核对（边 kind/端点实体、节点 label↔实体 name/别名、
  节点数值↔台账 data[]），主流程阶段 2 写入必做命令。
  v1.2：`--spec` 交叉校验升级为强制语义核对（边 kind/端点实体、节点 label↔实体 name/别名、
  节点数值↔台账 data[]），主流程阶段 2 写入必做命令。
  v1.1：`references/relation-kinds.json` 成为两脚本共用的唯一关系词表；
  补齐 `parallel` 图形实现（默认同层并列无连线 + 未对齐警告；`route: "double"` 双实线）。
- 复用：受控关系词表（relation-kinds.json）、导出检查清单、图例-数据映射规范均可直接搬到其他绘图任务。
- 已知边界：自动布局只做对齐/避让的浅层检查，复杂通路图仍需人工微调坐标；统计图表的统计方法选择不在范围内。
