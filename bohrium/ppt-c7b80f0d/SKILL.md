---
name: paper-to-deck-studio
description: >-
  把论文或研究材料组织成可编辑学术 PPT：先提取"问题—方法—证据—结论"主线形成页级叙事骨架，
  一页一个主张、要点全部带页码级证据映射，图表引用保留编号/单位/图注，
  讲稿备注与页面文字分离（过渡、强调点、备答），在给定模板/主题内排布，
  生成真正可编辑的 PPTX（不依赖 python-pptx 的纯标准库构建器），经 LibreOffice 真实渲染
  PDF/逐页 PNG 预览并做字体与版面检查。适用于论文转学术汇报 PPT、组会/答辩/会议报告及其编辑；
  不适用于论文精读结论生成、科研绘图本身的图形设计、学术写作润色。
  Use when the task is to turn a paper into an editable academic slide deck with per-slide
  claims, page-level evidence mapping, figure/table references, separated speaker notes,
  template-aware layout and real rendered previews.
---

# paper-to-deck-studio：主线成立、页页可回溯的论文转学术 PPT

## 1. 用途与适用条件

论文转 PPT 是结构重写，不是把段落切成行。本 Skill 走通「论文 → 主线骨架 → 页级主张与证据映射 →
模板内排版 → 可编辑 PPTX → 真实渲染预览」链路，针对典型失败：摘要段落顺序贴页主线丢失、
图表编号与引用错位、示意图当实验数据、数值单位被改写、长句溢出文本框、模板版式被覆盖、
备注缺失或照抄页面文字、换机/导出后字体崩坏。

**适用**：论文/研究材料转学术汇报 PPT（组会、答辩、会议报告），以及既有 deck 的编辑适配。
**不适用**：论文精读结论的生成、科研绘图本身的图形设计与美化、学术写作润色。

运行环境假定：平台预装 scientific-python（Python 3）、pdf-text-tool、pdf-render-tool、
office-renderer、font-discovery。核心构建器**仅依赖 Python 3 标准库**（在无网无 python-pptx 的
环境也能产出合法 PPTX）；模板仅支持单母版/单主题/标准16:9/安全非内容版式，超范围失败关闭。

## 2. 铁律（不可违反）

1. **论文即事实**：页面上的数字、单位、方法名称、结论表述与论文逐字一致；示意图不得当实验数据展示；
   他人结果不得当本文结果；材料未说的内容不上页。
2. **一页一主张**：每页一个可讲的 claim，要点是短语不是段落（≤6 条/页）；
   主线（问题→方法→证据→结论）来自论文贡献本身，不按段落顺序搬运。
3. **页级证据映射**：每条要点、每张图、每个数据主张必须登记来源（文件 + **页码** + 图/表编号），
   页脚展示证据行，完整映射写入 provenance.json。
4. **备注不重复页面**：讲稿备注写过渡、强调点、被问时的补充证据；与页面文字高度重复的备注视为失败。
5. **可编辑优先、诚实交付**：交付真 PPTX（文本框可改、逐页可编辑）+ 真实渲染 PDF/逐页 PNG 预览；
   图表无法提取、PDF 加密、公式为图片、模板占位符不足、字体缺失、页数超限分别记录。

## 3. 运行目录约定（Harbor 执行时）

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与 output_contract，**先读**：受众、时长、页数上限、模板要求 |
| `/input/` 其余文件 | 论文 PDF、（可能的）模板/起始 deck PPTX、补充材料 |
| `/skills/weekly-skill/` | 本 Skill（scripts/、styles/、references/、examples/） |
| `/app/work/` | 中间件：ppt_ledger.json、提取的图表 PNG、校验报告 |
| `/app/output/` | 交付：deck.pptx、deck.pdf、逐页 preview PNG、provenance/changes、result.json |

## 4. 标准工作流（七个阶段）

### 阶段 0：读输入、定契约
读 `/input/case.json`：记录 `case_id`、output_contract 全部字段、受众/时长/页数上限、
是否给定模板或起始 deck。用 pdf-text-tool 抽全文；用 pdfimages/pdf-render-tool 提取论文图表
（PNG 存入 /app/work/assets/，记录每张图来自哪一页哪个编号）。**先交最小完整 deck，再迭代**。
立即运行 `workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint"` 建立 partial 脚手架；
中间不重复调用，主产物、报告和预览齐备后在交付阶段统一登记一次。

### 阶段 1：主线骨架与页级台账
按 references/deck-structure.md 从论文提取主线（问题→方法→证据→结论→限制），
编写 `/app/work/ppt_ledger.json`（schema 见 references/spec-schema.md）：每页
`role/title/bullets(带页码来源)/figures(带编号与图注)/data_claims(带原文数值)/notes(讲稿)`。
校验：

```bash
python3 /skills/weekly-skill/scripts/ppt_ledger.py validate \
  --ledger /app/work/ppt_ledger.json --assets /app/work/assets \
  --report /app/work/ledger_report.json
```

`validate` 通过后**不要**再跑下面的修复步骤（省预算）。仅当它报出对应问题时才按需执行，
随后改用修复稿复验：

```bash
# 仅当报错为数字缺 file/page/quote 时
python3 /skills/weekly-skill/scripts/ppt_ledger.py repair \
  --ledger /app/work/ppt_ledger.json --assets /app/work/assets \
  --repaired-ledger /app/work/ppt_ledger.repaired.json \
  --report /app/work/numeric_repair_report.json
# 仅当 bullets 超 6 条或单条过长时；案例给定页数上限必须传入 --max-slides，
# 工具保证绝不因插入 backup 页突破上限（放不下则保留原文并如实 unresolved）
python3 /skills/weekly-skill/scripts/layout_repair.py \
  --ledger /app/work/ppt_ledger.repaired.json \
  --out /app/work/ppt_ledger.layout.json \
  --report /app/work/layout_repair_report.json \
  --max-slides <案例页数上限>
```

自动核对：页序连续、页数与时长匹配（约 1 页/分钟）、要点数量与长度、**要点页码来源齐全**、
图表文件存在且编号声明、**备注与页面文字不重复**（重叠度检查）、**全部可见文本数字被 data_claims 覆盖**。
每个 data_claim 必须有非空 `source.file/page/quote`，数值+单位须与引文相符；未登记数字、
缺来源字段均 exit 2（页码、图表编号等窄范围结构数字除外）。repair 仅在源文本中恰好一个
值+单位候选且页码可证明时填补；歧义、跨行或单位不符保持未解决，不得编造 quote/page。

### 阶段 2：版式与模板边界
无模板：选 `styles/` 预设（academic_light / academic_dark），16:9。
支持单母版、单主题、标准16:9、含 blank/无内容占位符版式且关系完整、无宏/外部依赖的模板；
保留真实母版/版式/主题，每页引用模板版式，但不做占位符级填充。超范围返回具体
unsupported_*、exit 2，result 只能 partial/failed 并写 limits。
内容页在主题内排布（references/evidence-mapping.md 说明占位符级适配的条件与降级）。

### 阶段 3：生成可编辑 PPTX
```bash
python3 /skills/weekly-skill/scripts/pptx_build.py \
  --ledger /app/work/ppt_ledger.json \
  --style /skills/weekly-skill/styles/academic_light.json \
  --assets /app/work/assets \
  --out /app/output/deck.pptx --report /app/output/build_report.json
# 可加 --template /input/<模板>.pptx；仅安全子集通过，超范围失败关闭
```
产物为真实可编辑 PPTX：每页文本框/图片/备注均为独立元素；页脚含证据行与页码。
**编辑任务**：修改 ledger 后重跑即复跑同一版式；changes.json 记录修改。

### 阶段 4：渲染预览与导出检查
```bash
python3 /skills/weekly-skill/scripts/deck_check.py \
  --pptx /app/output/deck.pptx --ledger /app/work/ppt_ledger.json \
  --out-prefix /app/output/deck --report /app/output/deck_report.json
```
自动完成：PPTX 包结构校验（slide/notes 数量与台账一致）→ LibreOffice（office-renderer）
真实转 PDF → pdftoppm 逐页 PNG 预览 → 字体可用性检查（fc-list / font-discovery）。
**LibreOffice 不可用时如实记录 export_failed，不伪造预览。** 渲染在全新临时目录完成并原子发布；
PPTX 页数、PDF 页数、预览 PNG 数必须一致且页码连续，默认渲染全部页；旧 PDF/PNG 不计入本次产物，
缺 pdftoppm/pdftocairo 或转换失败均为 render_failed。

### 阶段 5：人工核版
逐页查看 preview PNG：溢出、崩版、字体替换、图注错配、备注缺失。
发现问题改 ledger/spec 重跑（确定性：同一 ledger+style 产出同一 deck）。

### 阶段 6：溯源与变更记录
`provenance.json`：每页 → 要点/图/数据 → 论文页码与编号（页级证据映射全表）；
编辑任务另写 `changes.json`（修改前后、依据、确认人）。

### 阶段 7：交付 result.json
含 `case_id` 与 output_contract **全部原始字段**；模板见 references/result-contract.md。
主产物完成后统一登记一次：
`python3 /skills/weekly-skill/scripts/workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage enhanced --report /app/work/checkpoint_registered.json`。
`enhanced` 自动登记 output 下实际产物；work 中额外交付文件在同一命令以 `--file` 补充。
最后只运行 `python3 /skills/weekly-skill/scripts/make_result.py --case /input/case.json --output-dir /app/output --work-dir /app/work --status completed --source paper.pdf`。
该命令继承登记内容、派生 `checks` 并自动运行一次 `result_check.py`，非零退出码阻止交付，无需再单独调用门禁。
语义字段用 `--set FIELD=JSON` 补充，证据不足时改 `partial --limits "..."`；报告族配置为 ledger/build/deck（references/result-check-config.json）。
缺失摘要字段不阻断，声明与真实报告矛盾仍阻断。
构建与 deck 检查支持 `--strict-layout`；越界、缺字形、文本裁切、图例不一致和重叠进入 delivery_errors，
严格模式 exit 2，result_check 始终禁止其标 completed；普通美学建议仍为 warning。
构建写 `<out>.pptx.fingerprint.json`，覆盖 ledger、样式/布局、字体、源数据/图片、模板原始字节、
构建器及渲染器版本。PPTX ZIP 条目固定 1980-01-01 时间戳并按字典序写入，保证同输入跨进程字节一致；
deck_check 核验 PPTX 与指纹匹配并记录实际渲染器版本和交付指纹。

## 5. 输入输出速查

| 项 | 内容 |
|-|-|
| 输入 | case.json、task.md、论文 PDF、（可选）模板/起始 deck、补充材料 |
| 中间件 | ppt_ledger.json、assets/（论文图表 PNG）、ledger_report.json、build_report.json |
| 输出 | deck.pptx（可编辑源文件）、deck.pdf、preview_p01..N.png、provenance.json、changes.json、deck_report.json、result.json |

## 6. 异常处理

| 异常 | 处置 |
|-|-|
| 图表无法从 PDF 提取（扫描件/加密） | 用 pdf-render-tool 按页截图裁取并记录"位图来源页"；加密 PDF 直接 status=partial 并说明 |
| 公式为图片 | 以图片形式嵌入并注明"公式为原文图片，未转写"；不凭记忆重打公式 |
| 模板超出安全子集/要求占位符填充 | 具体 unsupported_*，partial/failed |
| 起始 deck 需编辑而非新建 | 使用受支持的显式编辑操作并核验未编辑页哈希；不支持即拒绝 |
| 字体缺失 | font-discovery 查替代并记录；PPTX 中保留原字体声明，预览报告替换情况 |
| 页数超限（case 给定上限） | 压缩到上限内：合并证据页、细节移 backup 页；超限原因与取舍写 result.json |
| 长标题/长要点溢出 | 构建器估算行数并警告；缩文案（保持与原文一致的短语），不缩到看不清的字号 |
| 无 LibreOffice | 交付 PPTX + export_failed 报告；不输出伪装预览 |

## 7. 最小调用示例

`examples/minimal/`：**合成示例**（明确标注，非正式案例）：虚构短文 paper.mock.md →
5 页 deck（标题/背景/方法/结果/结论），含页级证据映射、讲稿备注、论文图（脚本现生成）。
附完整命令序列与异常自测。

## 8. 维护信息

- 版本 1.0.0（2026-11，Playground 周赛提交版）。依赖：Python ≥3.8 标准库；
  LibreOffice（office-renderer）用于真实渲染预览；python-pptx 为可选增强（模板占位符适配）。
- 复用：styles/ 主题预设、deck-structure 页骨架、证据映射表、检查脚本可直接复用。
- 已知边界：仅支持经核验的安全模板子集；不做占位符级填充，复杂模板失败关闭
  （需要完全占位符级适配时安装 python-pptx 走增强路径）；图表 OCR 与公式转写不在范围内。
