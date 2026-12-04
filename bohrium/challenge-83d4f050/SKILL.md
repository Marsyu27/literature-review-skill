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
立即运行 `workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint"` 建立 partial 脚手架；
中间不重复调用，主产物、报告和预览齐备后在交付阶段统一登记一次。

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

### 阶段 2：拓扑布局规划 + 从台账派生 spec
按 references/pathway-layout.md 与 references/pathway-patterns.md 识别线性、并行分支、反馈环、
多区室转运、数据编码叠加五类模式；胞外→膜→胞质→核自上而下分区；上下游=信号流向；分支同层对齐；
反馈环用 `route: "arc"` 绕行；图面元素过多（>15 节点）时分子图而不是硬挤。

**spec 不要手写**：spec 与台账重复承载实体/关系/编码，手写需在最小示例中对齐 43 个一致性点
（每点错一处 `validate` 即 exit 2）。用台账派生，使 source_id/label/kind/端点/编码一致性由构造保证：

```bash
python3 /skills/weekly-skill/scripts/pathway_scaffold.py \
  --ledger /app/work/pathway_ledger.json \
  --out /app/work/pathway_spec.json --report /app/work/scaffold_report.json
```

派生稿只含台账已声明的内容（不补造实体/关系/数据）；泳道、跨膜骑跨、自转运双节点、反馈绕行、
编码接线、图例自动生成，几何为建议值。仅在需要调整布局时编辑坐标（几何改动不破坏台账一致性），
科学内容一律回台账改、改完重跑 scaffold，不在 spec 里改科学字段。

### 阶段 3：生成可编辑 SVG
```bash
python3 /skills/weekly-skill/scripts/pathway_build.py \
  --spec /app/work/pathway_spec.json \
  --out /app/output/pathway_editable.svg --warnings-out /app/work/svg_warnings.json \
  --strict-layout
# 若 strict 只剩节点/图例越界、边穿无关节点或标签碰撞，重跑时加 --auto-fix 再复核
```
特性：基因名斜体（`entity_class: gene` 自动处理）；修饰徽标（modify 边带 P/Ub 小圆标）；
证据线型；膜带与区室；节点填充色按表达量色阶（`encoding.fill_scale`，色阶图例自动生成并带
`source_id` 回指台账数据）；边框宽度编码显著性。`--auto-fix` 只移动几何（节点/图例钳入画布、
边绕行无关节点、标签避碰）并在 warnings JSON 记录 before/after，绝不改实体、关系、来源或科学文本；
无法修复的重叠/超尺寸仍保持 delivery_error。**编辑任务**：改 spec/SVG 中受影响元素，保留其余图层。

### 阶段 4：台账×图稿交叉校验
```bash
python3 /skills/weekly-skill/scripts/pathway_ledger.py validate \
  --ledger /app/work/pathway_ledger.json --spec /app/work/pathway_spec.json \
  --report /app/output/ledger_report.json
```
核对：图稿节点/边的 source_id 都在台账；**边 kind 与台账关系一致、端点经节点 source_id 回指一致、
节点 label 与实体 name/别名一致、可见数值与 data[] 一致（含单位）**，违反即 exit 2；
台账关系都有去向（未画的须说明）；节点区室与泳道一致；色阶/线宽编码的 source_id 指向台账数据条目。

### 阶段 5：导出合规与真实预览
```bash
python3 /skills/weekly-skill/scripts/export_check.py \
  --svg /app/output/pathway_editable.svg --out-prefix /app/output/pathway \
  --formats pdf,png --dpi 300 --font "Arial" --report /app/output/export_report.json
  # 临时目录导出并原子发布；核验本次非空产物、magic、PNG 像素/DPI、PDF 字体嵌入
pdftoppm -png -r 150 -singlefile /app/output/pathway.pdf /app/output/preview_pathway
```
检查项见 references/export-compliance.md（良构、文字未转曲、字体、线宽、尺寸、DPI）。
渲染器探测链 rsvg-convert → inkscape → cairosvg → LibreOffice → pdftoppm；全部不可用时
如实记录 export_failed 并保留 SVG，**不伪造导出件或预览**。

### 阶段 6：溯源与变更记录
`provenance.json`：图元 id → 台账条目 → 材料定位（文件/页/摘录）；
编辑任务另写 `changes.json`（修改前后、依据来源、确认人）。

### 编辑任务的未编辑部件不变式

按 `references/edit-operations.md` 提供 base/edited spec 与显式 ops，运行 `scripts/edit_check.py`。
除声明目标外，所有对象的文本、几何、样式、source_id、来源、数据引用和未知字段哈希必须不变；
提供前后 SVG 时逐 XML 图元核验。未声明修改、增删或不支持操作 exit 2；edit_report 失败不得标 completed。

### 阶段 7：交付 result.json
含 `case_id` 与 output_contract **全部原始字段**；模板见 references/result-contract.md：
status（completed/partial/failed）+ limits、files、sources（含材料版本）、uncertainty、
`checks` 由脚本派生。主产物完成后统一登记一次：
`python3 /skills/weekly-skill/scripts/workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage enhanced --report /app/work/checkpoint_registered.json`。
`enhanced` 自动登记 output 下实际产物；work 中额外交付文件在同一命令以 `--file` 补充。
最后只运行 `python3 /skills/weekly-skill/scripts/make_result.py --case /input/case.json --output-dir /app/output --work-dir /app/work --status completed --source paper.pdf`。
该命令继承登记内容、派生 checks 并自动运行一次 `result_check.py`，非零退出码阻止交付，无需再单独调用门禁。
语义字段用 `--set FIELD=JSON` 补充，证据不足时改 `partial --limits "..."`；报告族配置见 `references/result-check-config.json`（ledger/export）。
缺失摘要字段不阻断，声明与真实报告矛盾仍阻断。
构建与导出支持 `--strict-layout`；越界、缺字形、文本裁切、图例不一致和重叠进入 delivery_errors，
严格模式 exit 2，result_check 始终禁止其标 completed；普通美学建议仍为 warning。
SVG ID 使用稳定 sha256；构建指纹覆盖 spec/ledger、样式/布局、字体、数据/图片原始字节、构建器和
渲染器版本，导出报告另记录实际渲染器版本与交付指纹。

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
