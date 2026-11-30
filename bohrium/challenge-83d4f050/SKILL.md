---
name: bio-pathway-studio
description: >-
  从论文机制描述、实验记录或通路材料生成/编辑可复核的生物机制图与通路图：
  生物实体命名规范化（基因/蛋白/复合物/区室），相互作用语义区分（激活、抑制、结合、修饰
  磷酸化/泛素化、募集、转运）并标注证据强度，通路方向与跨膜/多区室拓扑布局（含分支与反馈环），
  颜色/线宽到表达量/显著性的图例编码一致性校验，交付分层可编辑 SVG、嵌入字体 PDF、高分辨率
  PNG 与真实渲染预览。适用于信号通路图、分子机制图、基因调控图、多区室通路图及其编辑；
  不适用于统计分析与统计结论、实验方案设计、论文写作与版式美化、纯数据图表（用 sci-chart-studio）。
  Use when the task is to generate or edit an editable biological mechanism or pathway diagram
  from source materials, with nomenclature control, interaction semantics, compartment topology,
  legend-data consistency and journal-compliant exports.
---

# bio-pathway-studio：可逐条质疑的生物机制图与通路图

## 1. 用途与适用条件

机制图不是装饰插图，而是一份可被逐条质疑的机制陈述。本 Skill 把「机制材料 → 实体/关系台账 →
拓扑布局 → 可编辑图稿 → 合规导出」走通为可复核链路，针对"画得像却不对"的失败：名词平铺成一圈
随意连线、激活抑制不分、上下游颠倒、跨膜受体画进膜内、区室错位、图例与配色线宽不一致、
只出位图、图中数值找不到数据来源。

**适用**：信号通路图、分子机制图、基因调控图、代谢/多区室通路图的生成与编辑。
**不适用**：数值统计与统计结论、实验方案与实验逻辑设计、论文写作与版式美化、纯数据图表。

运行环境假定：平台预装 scientific-python（Python 3 + matplotlib）、pdf-text-tool、pdf-render-tool、
office-renderer、font-discovery（见 `environment/resources.yaml`）。脚本仅依赖 Python 3 标准库；
渲染器运行时自动探测。

## 2. 铁律（不可违反）

1. **材料即事实**：`/input/` 的实际材料（论文 PDF、记录、数据表）是实体、关系、方向、数值的唯一来源；
   权威命名（如基因符号写法）只用于规范已有实体的书写，不用于补造材料没有的实体或关系。
2. **先登记、后画图**：实体、相互作用、数值先入台账 `pathway_ledger.json` 并校验通过，再画入图稿；
   图中每个节点、每条边、每个编码图例都带 `source_id` 回指台账。
3. **语义即图形**：相互作用类型决定箭头/端点样式（references/interaction-grammar.md），
   证据强度决定线型（strong 实线 / putative 长虚线 / uncertain 点线+?），禁止混用或随意连线。
4. **可编辑优先**：分层 SVG（layer-compartments/nodes/edges/legend）、真实文字、命名分组、基因名斜体；
   编辑任务改规格或源文件后重导，不涂改位图。
5. **诚实交付**：缺方向信息、名称歧义、数据与图示矛盾、字体/图元缺失、导出失败分别记录；
   部分完成写清边界；不伪造软件状态、来源或数据。

## 3. 运行目录约定（Harbor 执行时）

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与 output_contract，**先读**；记录 case_id 与全部契约字段 |
| `/input/` 其余文件 | 机制材料（论文 PDF、文字描述、数据表）、既有图稿（编辑任务） |
| `/skills/weekly-skill/` | 本 Skill（scripts/、references/、examples/） |
| `/app/work/` | 中间件：pathway_ledger.json、pathway_spec.json、校验报告 |
| `/app/output/` | 交付：可编辑 SVG、PDF/PNG、真实预览、溯源/变更记录、result.json |

脚本均接受显式路径参数，本地可用任意目录调试。

## 4. 标准工作流（七个阶段）

### 阶段 0：读输入、定契约
读 `/input/case.json`：记录 `case_id`、output_contract 全部字段、要求的图型范围（通路/机制/编辑）、
导出参数。用 pdf-text-tool 抽取材料文本。**先交最小完整链路，再迭代**（预算 64 请求/900 秒）。

### 阶段 1：实体/相互作用台账 + 命名校验
```bash
python3 /skills/weekly-skill/scripts/pathway_ledger.py validate \
  --ledger /app/work/pathway_ledger.json --report /app/work/ledger_report.json
```
台账（schema 见 references/spec-schema.md）：
- `entities[]`：`entity_class`（gene/protein/complex/metabolite/rna/cell/compartment）、`compartment`、
  `aliases`（同义名/旧名）、来源定位。命名遵循 references/bio-entity-naming.md：
  人源基因全大写斜体、蛋白全大写正体、小鼠首字母大写、复合物标注成员；校验器自动检查大小写约定、
  别名冲突、基因/蛋白同名区分。
- `relations[]`：`kind` ∈ activate/inhibit/bind/modify/translocate/recruit/indirect/flow/contains；
  `evidence` ∈ strong/putative/uncertain；`mod`（修饰类型 P/Ub/Ac/Me）；来源定位。
  校验器自动核对：转运关系的两端区室不同、结合伙伴同区室、端点实体已登记。
- `data[]`：入图数值（表达量、显著性、置信度、时间点）含单位与来源。

### 阶段 2：拓扑布局规划
按 references/pathway-layout.md：胞外→膜→胞质→核自上而下分区；膜用 `style: "membrane"` 双线条带，
跨膜节点 `transmembrane: true` 必须骑跨膜带（校验器检查）；上下游=信号流向；分支同层对齐；
反馈环用 `route: "arc"` 绕行主通路；图面元素过多（>15 节点）时分子图而不是硬挤。

### 阶段 3：生成可编辑 SVG
```bash
python3 /skills/weekly-skill/scripts/pathway_build.py \
  --spec /app/work/pathway_spec.json \
  --out /app/output/pathway_editable.svg --warnings-out /app/work/svg_warnings.json
```
特性：基因名斜体（`entity_class: gene` 自动处理）；修饰徽标（modify 边带 P/Ub 小圆标）；
证据线型；膜带与区室；节点填充色按表达量色阶（`encoding.fill_scale`，色阶图例自动生成并带
`source_id` 回指台账数据）；边框宽度编码显著性。**编辑任务**：改 spec/SVG 中受影响元素，保留其余图层。

### 阶段 4：台账×图稿交叉校验
```bash
python3 /skills/weekly-skill/scripts/pathway_ledger.py validate \
  --ledger /app/work/pathway_ledger.json --spec /app/work/pathway_spec.json \
  --report /app/output/ledger_report.json
```
核对：图稿节点/边的 source_id 都在台账；台账关系都有去向（未画的须说明）；节点区室与泳道一致；
色阶/线宽编码的 source_id 指向台账数据条目。

### 阶段 5：导出合规与真实预览
```bash
python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/pathway_editable.svg --out-prefix /app/output/pathway \
  --formats pdf,png --dpi 300 --font "Arial" --report /app/output/export_report.json
pdftoppm -png -r 150 -singlefile /app/output/pathway.pdf /app/output/preview_pathway
```
检查项见 references/export-compliance.md（良构、文字未转曲、字体、线宽、尺寸、DPI）。
渲染器探测链 rsvg-convert → inkscape → cairosvg → LibreOffice → pdftoppm；全部不可用时
如实记录 export_failed 并保留 SVG，**不伪造导出件或预览**。

### 阶段 6：溯源与变更记录
`provenance.json`：图元 id → 台账条目 → 材料定位（文件/页/摘录）；
编辑任务另写 `changes.json`（修改前后、依据来源、确认人）。

### 阶段 7：交付 result.json
含 `case_id` 与 output_contract **全部原始字段**；模板见 references/result-contract.md：
status（completed/partial/failed）+ limits、files、sources（含材料版本）、uncertainty、
checks（来自真实报告文件）。

## 5. 输入输出速查

| 项 | 内容 |
|-|-|
| 输入 | case.json、task.md、机制材料 PDF/文本、数据表、既有图稿（编辑任务） |
| 中间件 | pathway_ledger.json、pathway_spec.json、ledger_report.json、svg_warnings.json |
| 输出 | pathway_editable.svg、pathway.pdf/.png、preview_pathway.png、provenance.json、changes.json、export_report.json、result.json |

## 6. 异常处理

| 异常 | 处置 |
|-|-|
| 输入缺方向信息 | 该关系按 `indirect` 点线绘制并在台账 uncertainty 登记；禁止猜方向 |
| 名称歧义（基因与蛋白同名、同义名冲突） | 校验器 warn；用 entity_class+aliases 消歧后在图注说明，不擅自合并 |
| 输入数据与图示矛盾 | 以材料数据为准改图；矛盾点写 uncertainty 并说明取舍 |
| 实体过多图面不可读 | >15 节点时按区室/分支拆子图，主图保留主干并在 result.json 说明 |
| 修饰类型材料未指明 | 用 modify + `mod: "?"`，按 uncertain 线型绘制 |
| 字体/图元缺失 | font-discovery 查替代并记录；SVG 保留原字体声明 |
| 无可用渲染器 | 交付 SVG + export_failed 报告；不输出伪装位图 |
| 预算紧张 | 先交主干通路最小完整链路，再补分支/反馈环/编码 |

## 7. 最小调用示例

`examples/minimal/`：**合成示例**（明确标注，非正式案例）：虚构配体-受体-激酶-转录因子通路
（含跨膜、磷酸化、核转运、反馈抑制、表达量色阶编码），附完整命令序列与异常自测。

## 8. 维护信息

- 版本 1.0.0（2026-11，Playground 周赛提交版）。依赖：Python ≥3.8 标准库（绘图无需 matplotlib）。
- 复用：interaction-grammar、bio-entity-naming、布局模板、export 预设可直接搬到其他机制图任务。
- 已知边界：自动布局只做对齐/避让浅层检查，复杂拓扑需人工定坐标；命名规范覆盖人/小鼠常见约定，
  其他物种按材料书写并在 uncertainty 说明。
