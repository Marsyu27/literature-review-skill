---
name: apparatus-route-studio
description: >-
  从装置清单、装配说明、工艺描述或研究方案生成/编辑可复核的实验装置图、编号工艺流程图与技术路线图：
  抽取"部件—接口—连接—步骤—流向—阶段"结构化中间表示并逐条溯源，
  区分物料/能量/信息三种流向线型，处理分流合流、循环回流与废料出口，
  步骤编号与正文逐条对照，技术路线按阶段与里程碑表达推进依赖，
  交付分层可编辑 SVG、嵌入字体 PDF、高分辨率 PNG 与真实渲染预览。
  适用于实验装置图、装配关系图、工艺流程图、技术路线图及其编辑；
  不适用于数据分析与数值拟合、实验方案科学合理性判断、论文排版与投稿格式适配、机制通路图（用 bio-pathway-studio）。
  Use when the task is to generate or edit an editable experimental apparatus diagram,
  numbered process flowchart, or technical roadmap from source materials, with
  port-level connections, medium-typed flows, step numbering and stage dependencies.
---

# apparatus-route-studio：可逐条对照的实验装置与技术路线图

## 1. 用途与适用条件

装置图与技术路线图不是装饰：每个部件、每条管路、每个箭头、每个编号都对应真实实验条件。
本 Skill 把「材料 → 结构化中间表示 → 布图 → 可编辑源文件 → 合规导出」走通为可复核链路，
针对"画得像却不对"的失败：部件名与材料对不上、管路被凭空补齐、流向箭头反向、
步骤编号与正文错位、图例与图形不一致、只出位图、中文导出变方框。

**适用**：实验装置图、装配/接口关系图、带编号的工艺流程图（含并行支路、循环回流、终止条件）、
阶段-里程碑式技术路线图。**不适用**：数据分析与数值拟合；实验方案本身的合理性判断；
论文排版与期刊格式适配；分子机制通路图。

运行环境假定：平台预装 scientific-python（Python 3）、pdf-text-tool、pdf-render-tool、
office-renderer、font-discovery。脚本仅依赖 Python 3 标准库；渲染器运行时自动探测。

## 2. 铁律（不可违反）

1. **材料即事实**：部件名称、数量、接口、连接、步骤顺序、流向、阶段划分一律来自 `/input/` 实际材料；
   材料没说的连接**禁止凭空补齐**——缺口登记 uncertainty 并用问号标注，不画猜测管路。
2. **先登记、后画图**：部件/接口/连接/步骤/阶段先入台账 `apparatus_ledger.json` 并校验通过，
   图中每个元素带 `source_id` 回指台账。
3. **流向有语义**：物料/能量/信息三种介质各有线型（references/apparatus-grammar.md）；
   每条连接从出端口到入端口，方向与材料一致；不允许断头箭头（端口未连接必须声明为
   进料口/产品口/废料口）。
4. **编号即对照**：步骤编号与材料正文顺序逐条对应，连续不重号；技术路线的阶段依赖必须成链不成环。
5. **可编辑优先、诚实交付**：分层 SVG、真实文字、命名分组；编辑任务改规格后重导；
   参数缺失、描述歧义、接口冲突、字体缺失、导出失败分别记录；不伪造来源、数据或软件状态。

## 3. 运行目录约定（Harbor 执行时）

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与 output_contract，**先读** |
| `/input/` 其余文件 | 装置清单、装配说明、工艺描述、研究方案、既有图稿（编辑任务） |
| `/skills/weekly-skill/` | 本 Skill（scripts/、references/、examples/） |
| `/app/work/` | 中间件：apparatus_ledger.json、route_spec.json、校验报告 |
| `/app/output/` | 交付：可编辑 SVG、PDF/PNG、真实预览、溯源/变更记录、result.json |

脚本均接受显式路径参数，本地可用任意目录调试。

## 4. 标准工作流（七个阶段）

### 阶段 0：读输入、定契约
读 `/input/case.json`：记录 `case_id`、output_contract 全部字段、图型（装置/流程/技术路线/编辑）、
导出参数。**先交最小完整链路，再迭代**（预算 64 请求/900 秒）。
立即运行 `workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint"` 建立 partial 脚手架；
中间不重复调用，主产物、报告和预览齐备后在交付阶段统一登记一次。

### 阶段 1：结构化台账 + 校验
```bash
python3 /skills/weekly-skill/scripts/apparatus_ledger.py validate \
  --ledger /app/work/apparatus_ledger.json --report /app/work/ledger_report.json
```
台账（schema 见 references/spec-schema.md）：
- `parts[]`：部件（同类部件用 `index` 区分，如 P-1/P-2）、关键参数（数值+单位+来源）。
- `ports[]`：接口（`direction` in/out，`medium` material/energy/information）。
- `connections[]`：端口到端口的连接；`role` ∈ main/split/merge/recycle/waste/utility。
- `steps[]`：带 `seq` 的步骤，编号与正文对照；`kind` ∈ action/parallel/loop-back/terminal。
- `stages[]`（技术路线）：阶段目标、方法、输入输出、`depends_on` 依赖、里程碑。
校验器自动核对：连接端点存在、出→入方向兼容、端口复用须声明分流/合流、步骤编号连续唯一、
阶段依赖无环（拓扑检查）、来源定位齐全。

### 阶段 2：布图规划
按 references/apparatus-grammar.md、technical-route.md 与 apparatus-symbols.md：先选部件符号、
端口、介质线型和阶段路线模板；主流向自左而右（或自上而下），装置图部件按装配关系排布并对齐接口；
流程图主序列居中、并行支路同层、循环回流走 `arc` 绕行；技术路线按阶段分泳道，
里程碑用菱形，阶段间只画依赖声明过的输入输出箭头。

### 阶段 3：生成可编辑 SVG
```bash
python3 /skills/weekly-skill/scripts/route_build.py \
  --spec /app/work/route_spec.json \
  --out /app/output/route_editable.svg --warnings-out /app/work/svg_warnings.json \
  --strict-layout
# 若 strict 只剩几何越界、管线穿越无关节点或标签碰撞，重跑时加 --auto-fix 再复核
```
特性：端口小方块 + 端口名、介质线型（物料粗实线/能量橙色/信息蓝色虚线）、
步骤编号圆徽标（与台账步骤对应）、回流弧线、阶段泳道与里程碑菱形、局部放大标注框。
`--auto-fix` 只调整几何并在 warnings JSON 记录 before/after，不改部件、端口、介质、来源或科学文本；
不可修复的节点重叠/超尺寸仍保持 delivery_error。**编辑任务**：改 spec/SVG 中受影响元素，保留其余图层与溯源属性。

### 阶段 4：台账×图稿交叉校验
```bash
python3 /skills/weekly-skill/scripts/apparatus_ledger.py validate \
  --ledger /app/work/apparatus_ledger.json --spec /app/work/route_spec.json \
  --report /app/output/ledger_report.json
```
核对：图稿元素 source_id 全部可回溯且**禁止 stage* 前缀放行**；连接的端点、端口、介质、角色
与台账逐项一致；节点 label 匹配 name/别名、可见数值登记于 data[]，违反即 exit 2；
台账连接都有去向（未画须说明）；图中步骤编号与台账一致；无凭空管路。

### 阶段 5：导出合规与真实预览
```bash
python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/route_editable.svg --out-prefix /app/output/route \
  --formats pdf,png --dpi 300 --font "Arial" --report /app/output/export_report.json
  # 临时目录导出并原子发布；核验本次非空产物、magic、PNG 像素/DPI、PDF 字体嵌入
pdftoppm -png -r 150 -singlefile /app/output/route.pdf /app/output/preview_route
```
检查项见 references/export-compliance.md（良构、文字未转曲、字体、线宽、尺寸、DPI、CJK 字体）。
渲染器探测链 rsvg-convert → inkscape → cairosvg → LibreOffice → pdftoppm；全部不可用时
如实记录 export_failed 并保留 SVG，**不伪造导出件或预览**。

### 阶段 6：溯源与变更记录
`provenance.json`：图元 → 台账条目 → 材料定位；编辑任务另写 `changes.json`（前后对照、依据、确认人）。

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
| 输入 | case.json、task.md、装置清单/工艺描述/研究方案、既有图稿（编辑任务） |
| 中间件 | apparatus_ledger.json、route_spec.json、ledger_report.json、svg_warnings.json |
| 输出 | route_editable.svg、route.pdf/.png、preview_route.png、provenance.json、changes.json、export_report.json、result.json |

## 6. 异常处理

| 异常 | 处置 |
|-|-|
| 部件参数缺失 | 图中只画材料给出的参数；缺失项登记 uncertainty，不编造规格 |
| 工艺描述歧义（顺序/并行不明） | 按材料措辞选择最接近的结构，歧义处登记并加 "?" 标注 |
| 接口信息冲突（A 说接 B，B 说接 C） | 以可核验的一处为准，冲突双方来源都登记，result.json 说明取舍 |
| 材料未说明的连接 | **不画**；在 uncertainty 列出缺口，需要时在图中用问号虚线标出待确认 |
| 编号与正文对不上 | 以正文顺序为准重排编号，changes.json 记录更正 |
| 字体缺失/中文方框 | font-discovery 查 CJK 字体（Noto Sans CJK/WenQuanYi），替代或改英文标注均记录 |
| 画布溢出/部件过多 | 分区/分页拆子图，主图保留主线并在 result.json 说明 |
| 无可用渲染器 | 交付 SVG + export_failed 报告；不输出伪装位图 |

## 7. 最小调用示例

`examples/minimal/`：**合成示例**（明确标注，非正式案例）：虚构"进料罐→泵→反应器→分离器"
装置（含物料/能量/信息三介质、回流、废料口、步骤编号 1–4），附完整命令序列与异常自测。

## 8. 维护信息

- 版本 1.0.0（2026-11，Playground 周赛提交版）。依赖：Python ≥3.8 标准库。
- 复用：apparatus-grammar、编号规则、阶段布局模板、导出预设可直接搬到其他装置/路线任务。
- 已知边界：自动布局只做对齐/避让浅层检查，复杂装配需人工定坐标；端口级管路走向
  （绕过其他部件的绕行）需人工指定 route，脚本只保证端点与方向正确。
