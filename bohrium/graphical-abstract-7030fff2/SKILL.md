---
name: graphical-abstract-studio
description: >-
  从论文、研究描述或实验记录生成/编辑可复核的单页 Graphical Abstract（图形摘要）：
  先做"面板—要点"映射（问题→方法→结果→结论），每个实体、关系、数值带来源定位；
  核心结果按视觉通道（颜色/长度/面积）编码并与图例、单位一一对应；
  用确定性版式模板保证同一输入稳定复现同一结构；
  交付分层可编辑 SVG、嵌入字体 PDF、高分辨率 PNG 与真实渲染预览。
  适用于论文图形摘要、基金申请单页视觉摘要、成果汇报首页图及其编辑；
  不适用于论文正文写作、统计分析、实验方案设计、复杂机制通路详图（用 bio-pathway-studio）。
  Use when the task is to generate or edit an editable single-page graphical abstract from
  source materials, with panel-point storyline mapping, visual-channel data encoding,
  deterministic reproducible layout, and journal-compliant exports.
---

# graphical-abstract-studio：可回溯、可复现的单页图形摘要

## 1. 用途与适用条件

图形摘要是被快速浏览也最容易被误读的一页。本 Skill 把「材料 → 面板-要点映射 → 视觉通道编码 →
确定性版式 → 可编辑源文件 → 合规导出」走通为可复核链路，针对典型失败：实体张冠李戴、
因果方向相反、图例与数据编码不对应、同一份材料两次运行两套版式、只留 PNG 截图无法复核、
图中数字找不到来源、画布溢出/字体被替换后只能整张重画。

**适用**：论文 Graphical Abstract、基金/汇报单页视觉摘要的生成与编辑。
**不适用**：论文正文写作、统计分析与统计结论、实验方案设计、大画布机制详图与海报版式。

运行环境假定：平台预装 scientific-python（Python 3）、pdf-text-tool、pdf-render-tool、
office-renderer、font-discovery。脚本仅依赖 Python 3 标准库；渲染器运行时自动探测。

## 2. 铁律（不可违反）

1. **材料即事实**：实体、关系、数值、结论一律来自 `/input/` 实际材料；图中每个数字都能回到
   来源记录；材料没有的信息进不了图（需要时进 uncertainty）。
2. **面板—要点先行**：先做 storyline 台账（`ga_ledger.json`）：每个面板一个角色
   （question/method/result/conclusion），每个要点带来源；**必须上图的进面板，只能进图注的写进 caption 清单**。
3. **通道一一对应**：数据 → 视觉通道（颜色/长度/面积/亮度）的映射在台账登记；图例、色阶、
   单位与原始数据严格一致；默认色板色觉安全并做灰度可区分性检查。
4. **版式确定**：布局由版式模板（layouts/）+ 规格唯一确定，同一输入两次运行产出结构一致的图稿；
   构建器输出 spec 指纹（sha256）供两次运行比对。
5. **可编辑优先、诚实交付**：分层 SVG、真实文字、命名图层；编辑任务改规格后重导；
   缺数值、实体歧义、文字溢出、字体缺失、画布超限、导出失败分别记录；不伪造来源与数据。

## 3. 运行目录约定（Harbor 执行时）

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与 output_contract，**先读** |
| `/input/` 其余文件 | 论文 PDF、研究描述、实验记录、数据表、既有图稿（编辑任务） |
| `/skills/weekly-skill/` | 本 Skill（scripts/、layouts/、references/、examples/） |
| `/app/work/` | 中间件：ga_ledger.json、ga_spec.json、校验报告 |
| `/app/output/` | 交付：可编辑 SVG、PDF/PNG、真实预览、溯源/变更记录、result.json |

## 4. 标准工作流（七个阶段）

### 阶段 0：读输入、定契约
读 `/input/case.json`：记录 `case_id`、output_contract 全部字段、目标画布/导出参数。
用 pdf-text-tool 抽取材料。**先交最小完整链路（四角色面板 + 一个数据编码 + 导出），再迭代**。
立即运行 `workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint"` 建立 partial 脚手架；
中间不重复调用，主产物、报告和预览齐备后在交付阶段统一登记一次。

### 阶段 1：storyline 台账 + 校验
```bash
python3 /skills/weekly-skill/scripts/ga_ledger.py validate \
  --ledger /app/work/ga_ledger.json --report /app/work/ledger_report.json
```
台账（schema 见 references/spec-schema.md）：
- `storyline[]`：面板序列 `seq` + `role`（question/method/result/conclusion）+ `key_points[]`
  （每条带来源；标记 `on_figure: true/false`——false 的进图注不进图）。
- `entities[]` / `relations[]`：上图的实体与关系（方向、类型），带来源。
- `data[]`：上图数值（值、单位、条件、来源）。
- `channels[]`：数据 → 视觉通道映射（channel ∈ color/length/area/brightness，含色阶定义）。
校验器自动核对：角色覆盖完整（缺角色警告）、要点均有来源、数值均有单位、通道引用的数据已登记、
`on_figure` 要点数 ≤3/面板（超出警告——单页承载力）。

### 阶段 2：版式选择
从 `layouts/` 三套模板择优：`flow_1x4` 横向四联、`grid_2x2` 田字格、`radial_focus` 结果中央聚焦
（规范见 references/layout-templates.md）：
阅读顺序由面板 seq 与流向箭头固定；字号层级 title > 面板标题 > 正文 > 图注；视觉焦点放结果面板。

### 阶段 3：生成可编辑 SVG
```bash
python3 /skills/weekly-skill/scripts/ga_build.py \
  --spec /app/work/ga_spec.json --layout /skills/weekly-skill/layouts/flow_1x4.json \
  --out /app/output/ga_editable.svg --warnings-out /app/work/svg_warnings.json \
  --strict-layout
# 若 strict 只剩节点/图例越界、边穿无关节点或标签碰撞，重跑时加 --auto-fix 再复核
```
输出指纹（spec sha256）用于复现性比对。特性：角色色带面板头、阅读顺序徽标与面板间流向箭头、
面板内迷你条形图（长度通道，含单位）、色阶样例（颜色通道）、交互箭头（activate/inhibit/flow）、
文字溢出与最小字号检查、角色色灰度可区分性警告。`--auto-fix` 只移动节点/图例、绕行边或避开标签碰撞，
并在 warnings JSON 记录 before/after；模板槽位、图表与所有科学内容不变，不可修复项仍阻断交付。

### 阶段 4：台账×图稿交叉校验
```bash
python3 /skills/weekly-skill/scripts/ga_ledger.py validate \
  --ledger /app/work/ga_ledger.json --spec /app/work/ga_spec.json \
  --report /app/output/ledger_report.json
```
核对：图稿元素 source_id 全部可回溯；**边 kind/端点、节点 name/别名、key_point_texts 与图表
数值/单位均与台账逐项一致**，违反即 exit 2；on_figure 要点都有去向；图中无台账无据的实体/数值。

### 阶段 5：导出合规与真实预览
```bash
python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/ga_editable.svg --out-prefix /app/output/ga \
  --formats pdf,png --dpi 300 --font "Arial" --report /app/output/export_report.json
pdftoppm -png -r 150 -singlefile /app/output/ga.pdf /app/output/preview_ga
```
检查项见 references/export-compliance.md。渲染器探测链 rsvg-convert → inkscape → cairosvg →
LibreOffice → pdftoppm；全部不可用时如实记录 export_failed 并保留 SVG，**不伪造导出件或预览**。
导出先写临时目录并原子发布；仅接受本次非空产物，核验 magic、PNG 像素/DPI 与 PDF 字体嵌入。

### 阶段 6：溯源与变更记录
`provenance.json`：面板/要点/图元/数值 → 材料定位；编辑任务另写 `changes.json`。

### 编辑任务的未编辑部件不变式

按 `references/edit-operations.md` 提供 base/edited spec 与显式 ops，运行 `scripts/edit_check.py`。
除声明目标外，所有对象的文本、几何、样式、source_id、来源、数据引用和未知字段哈希必须不变；
提供前后 SVG 时逐 XML 图元核验。未声明修改、增删或不支持操作 exit 2；edit_report 失败不得标 completed。

### 阶段 7：交付 result.json
含 `case_id` 与 output_contract **全部原始字段**；模板见 references/result-contract.md。
主产物完成后统一登记一次：
`python3 /skills/weekly-skill/scripts/workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage enhanced --report /app/work/checkpoint_registered.json`。
`enhanced` 自动登记 output 下实际产物；work 中额外交付文件在同一命令以 `--file` 补充。
最后只运行 `python3 /skills/weekly-skill/scripts/make_result.py --case /input/case.json --output-dir /app/output --work-dir /app/work --status completed --source paper.pdf`。
该命令继承登记内容、派生 `checks` 并自动运行一次 `result_check.py`，非零退出码阻止交付，无需再单独调用门禁。
语义字段用 `--set FIELD=JSON` 补充，证据不足时改 `partial --limits "..."`；报告族由 `references/result-check-config.json` 配置为 ledger/export。
缺失摘要字段不阻断，声明与真实报告矛盾仍阻断。
构建与导出支持 `--strict-layout`；越界、缺字形、文本裁切、图例不一致和重叠进入 delivery_errors，
严格模式 exit 2，result_check 始终禁止其标 completed；普通美学建议仍为 warning。
SVG ID 使用稳定 sha256；构建指纹覆盖 spec/ledger、样式/布局、字体、数据/图片原始字节、构建器和
渲染器版本，导出报告另记录实际渲染器版本与交付指纹。

## 5. 输入输出速查

| 项 | 内容 |
|-|-|
| 输入 | case.json、task.md、论文 PDF/研究描述/数据表、既有图稿（编辑任务） |
| 中间件 | ga_ledger.json、ga_spec.json、ledger_report.json、svg_warnings.json |
| 输出 | ga_editable.svg、ga.pdf/.png、preview_ga.png、provenance.json、changes.json、export_report.json、result.json |

## 6. 异常处理

| 异常 | 处置 |
|-|-|
| 材料缺关键数值 | 该面板改定性表达；缺失登记 uncertainty，不编造数字 |
| 实体歧义（同名不同物） | 台账 aliases 消歧后二选一并在图注说明；不混画 |
| 要点过多单页放不下 | 按 on_figure 优先级裁剪到 ≤3 条/面板，其余进 caption 清单并在 result.json 说明 |
| 文字溢出/字号过小 | 构建器警告；缩文案或调版面，不硬压到 9px 以下 |
| 画布超限 | 构建器警告；换模板或拆子图，元素不出画布 |
| 字体缺失/中文方框 | font-discovery 查 CJK 字体，替代或改英文标注均记录 |
| 两次运行版式不一致 | 比对 spec 指纹定位差异来源；版式只能由模板+spec 决定 |
| 无可用渲染器 | 交付 SVG + export_failed 报告；不输出伪装位图 |

## 7. 最小调用示例

`examples/minimal/`：**合成示例**（明确标注，非正式案例）：虚构"催化剂降解染料"研究的四联
图形摘要（问题→方法→结果[迷你条形图]→结论），附完整命令序列与异常自测。

## 8. 维护信息

- 版本 1.0.0（2026-11，Playground 周赛提交版）。依赖：Python ≥3.8 标准库。
- 复用：layouts/ 版式模板、visual-channels 规范、导出预设可直接搬到其他单页图任务。
- 已知边界：面板内布局只做对齐/避让浅层检查，复杂构图需人工定坐标；面积通道仅支持
  成比例缩放提示，精确面积图建议改用长度通道。
