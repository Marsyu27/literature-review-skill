---
name: academic-deck-studio
description: >-
  学术 PPT 生成与编辑：从论文/提纲生成页级骨架（每页一个叙事角色与主张），按指令做内容编辑
  （压缩、扩写、换受众、换语言，保持术语与数字不变式），从论文图表还原或按数据表重绘图表
  （明确哪些可重绘、哪些只能引用原图），多轮迭代全程版本可比对、可回退、逐轮 diff，
  在给定母版/模板约束内排布，产出真可编辑 PPTX（纯标准库构建器）并经 LibreOffice 真实渲染
  逐页预览检查。适用于组会/开题/答辩/评审等学术演示稿的生成、改写与迭代；
  不适用于论文精读与文献综述、数据可视化算法本身、学术写作润色、PPT 软件开发。
  Use when the task is to generate or iteratively edit an editable academic slide deck from a
  paper or outline, with instruction-driven edits (compress/expand/audience/language), figure
  restore-or-redraw decisions, version diffs and rollback, template constraints, and real
  rendered previews.
---

# academic-deck-studio：可生成、可改写、可回退的学术 PPT

## 1. 用途与适用条件

学术 PPT 的难点是取舍与重排，而迭代场景的难点是"改不坏、说得清、回得去"。本 Skill 覆盖三件事：
**生成**（论文 → 页级骨架 → 可编辑 PPTX）、**编辑**（按指令压缩/扩写/换受众/换语言，保持术语、
符号与数字一致）、**迭代**（每轮版本留痕、逐轮 diff、随时回退重跑同一版式）。
针对典型失败：段落塞满页面、数字按印象取整、占位图或凭空曲线、模板风格被覆盖、
改一页改坏母版与后续页、导出后字体替换/文字溢出/图片被裁、多轮后说不清哪版是交付版。

**适用**：学术演示稿的生成、指令化改写、图表插入（还原或重绘）、多轮迭代与版本管理。
**不适用**：论文精读与文献综述、数据可视化算法本身、学术写作润色、PPT 软件开发。

运行环境假定：平台预装 scientific-python（Python 3）、pdf-text-tool、pdf-render-tool、
office-renderer、font-discovery。核心构建器**仅依赖 Python 3 标准库**；
LibreOffice 用于真实渲染；模板仅支持单母版/单主题/标准16:9/安全非内容版式，超范围失败关闭。

## 2. 铁律（不可违反）

1. **论文即事实**：数字、单位、术语、结论与论文逐字一致；**不按印象取整**；
   图表要么还原原图要么按源数据表重绘——**禁止占位图与凭空曲线**。
2. **一页一角色一主张**：每页承担明确的叙事角色（背景/方法/证据/讨论/结论），要点 ≤6 条。
3. **编辑有不变式**：改写后该页原有数字不得丢失（除非显式删除该要点），**不得出现无来源的新数字**，
   术语表中的术语不得消失或被改写——`deck_edit.py` 强制检查。
4. **迭代有账本**：每轮修改保存一个 ledger 版本（v1、v2…），changes.json 记录每轮改了什么、
   为什么、谁改的；任意两版可 diff，任意旧版可重新构建回退；交付版在 result.json 指明。
5. **可编辑优先、诚实交付**：真 PPTX + 真实渲染 PDF/逐页 PNG；缺图、位图无法取数、
   模板槽位不足、字体缺失、页数超限、导出失败分别记录。

## 3. 运行目录约定（Harbor 执行时）

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与 output_contract，**先读**：受众/时长/页数/模板、生成还是编辑任务 |
| `/input/` 其余文件 | 论文 PDF、（可能的）模板或起始 deck、数据表、编辑指令 |
| `/skills/weekly-skill/` | 本 Skill（scripts/、styles/、references/、examples/） |
| `/app/work/` | 中间件：ppt_ledger.vN.json、edit_ops.json、assets/、各轮 changes 与 diff |
| `/app/output/` | 交付：deck.pptx、deck.pdf、逐页预览、provenance/changes/versions、result.json |

## 4. 工作流 A：生成（从论文到首版 deck）

1. **读输入定契约**：受众/时长/页数上限/模板要求；pdf-text-tool 抽全文；pdfimages/pdf-render-tool
   提取论文图表，按 `fig2_p4.png`（编号+页码）命名存入 assets/，防张冠李戴。随后立即运行
   `workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint"`。
   中间不重复调用；首版 deck、报告和预览齐备后在交付阶段统一登记一次。
2. **页级台账**：按 references/deck-structure.md 规划页序（每页角色与主张），写
   `ppt_ledger.v1.json`（schema 见 references/spec-schema.md），校验：
   `python3 /skills/weekly-skill/scripts/ppt_ledger.py validate --ledger ppt_ledger.v1.json --assets assets/ --report ledger_report.json`
   （页码证据必填、备注不与页面重复、全部可见文本数字被 data_claims 覆盖、页数与时长匹配；
   每个 data_claim 的 source.file/page/quote 均必填，未登记数字 exit 2；`meta.max_slides` 等声明的
   页数上限是硬约束，超出 exit 2）。`validate` 通过后不要再跑修复步骤（省预算）；仅当报出数字来源缺失时运行
   `ppt_ledger.py repair --ledger ppt_ledger.v1.json --assets assets/ --repaired-ledger ppt_ledger.v1.repaired.json --report numeric_repair_report.json`
   （只有唯一无歧义候选才填补），仅当 bullets 超 6 条或单条过长时运行
   `layout_repair.py --ledger ppt_ledger.v1.repaired.json --out ppt_ledger.v1.layout.json --report layout_repair_report.json --max-slides <案例页数上限>`
   做结构拆分/移 backup（不改科学措辞，且绝不因插页突破上限）；之后构建与渲染一律使用最终修复稿。
3. **构建**：`python3 /skills/weekly-skill/scripts/pptx_build.py --ledger ppt_ledger.v1.json --style styles/academic_light.json --assets assets/ --out deck.v1.pptx --report build_report.json`
   可加 --template 使用安全模板子集：单母版/单主题/标准16:9/安全非内容版式且关系完整；
   保留真实母版/版式/主题，不做占位符级填充。超范围 unsupported_*/exit 2、partial/failed。
4. **渲染检查**：`python3 /skills/weekly-skill/scripts/deck_check.py --pptx deck.v1.pptx --ledger ppt_ledger.v1.json --out-prefix deck.v1 --report deck_report.json`
   结构校验 + LibreOffice 真实转 PDF + 逐页 PNG 预览；逐页核版。渲染使用全新临时目录并原子发布，
   PPTX/PDF/PNG 页数必须一致、页码连续、默认全量渲染；旧产物不计入，本次失败即 render_failed。
5. **统一登记与终检**：主产物完成后运行一次
   `python3 /skills/weekly-skill/scripts/workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage enhanced --report /app/work/checkpoint_registered.json`。
   `enhanced` 自动登记 output 下实际产物；work 中额外交付文件在同一命令以 `--file` 补充。最后只运行
   `python3 /skills/weekly-skill/scripts/make_result.py --case /input/case.json --output-dir /app/output --work-dir /app/work --status completed --source paper.pdf`。
   该命令继承登记内容、派生 `checks` 并自动运行一次 `result_check.py`，非零退出码阻止交付，无需再单独调用门禁。
   语义字段用 `--set FIELD=JSON` 补充，证据不足时改 `partial --limits "..."`；报告族配置见 references/result-check-config.json。
   缺失摘要字段不阻断，声明与真实报告矛盾仍阻断。
   构建与 deck 检查支持 `--strict-layout`；越界、缺字形、文本裁切、图例不一致和重叠进入 delivery_errors，
   严格模式 exit 2，result_check 始终禁止其标 completed；普通美学建议仍为 warning。
   构建指纹覆盖 ledger、样式/布局、字体、源数据/图片、模板原始字节、构建器及渲染器版本；
   PPTX ZIP 固定 1980-01-01 时间戳、条目字典序，同输入跨进程字节一致，deck_check 核验字节与指纹。

## 5. 工作流 B：编辑与迭代（指令化改写 + 版本管理）

1. **写编辑指令** `edit_ops.json`（references/edit-operations.md）：
   `move/drop/merge/rewrite` 四类操作；压缩/扩写/换受众/换语言的**文字改写由 Agent 完成**
   并作为 rewrite 操作的内容，脚本负责应用与检查；`glossary` 登记必须保持一致的术语。
2. **应用并检查**：
   `python3 /skills/weekly-skill/scripts/deck_edit.py apply --edits edit_ops.json --assets assets/ --skill-dir /skills/weekly-skill`
   产出新 ledger 版本（自动重排页序）、changes 记录，并对新版重新全量校验。
   **数字不变式**（原数字不得丢失、新数字必须登记来源）与**术语一致性**失败即 exit 2；
   仅显式 drop 整页可豁免。diff 按稳定 slide id/index，包含图片、数据主张、来源与角色变化。
   每个未编辑页的全部字段（图元、几何、source.file/page/quote、data_claims、role、notes 及未知字段）
   规范化 SHA-256 必须不变；未声明修改、增删、顺序变化及未知 op 均拒绝。可选 --base-pptx/--edited-pptx
   进一步比较未编辑页 XML、关系与媒体哈希；未提供时明确标 unavailable，不宣称已完成深层检查。
3. **重建与渲染**：用新 ledger 重跑 pptx_build + deck_check，得到 deck.v2.pptx 与逐页预览。
4. **逐轮 diff**：
   `python3 /skills/weekly-skill/scripts/deck_edit.py diff --a ppt_ledger.v1.json --b ppt_ledger.v2.json --report diff_v1_v2.json`
   幻灯片级差异（增/删/改、要点数变化、备注是否变化）。
5. **回退**：任意旧版 ledger 直接重跑工作流 A 第 3–4 步即恢复该版 deck——版式确定性保证
   同一 ledger 产出同一 deck。交付时在 result.json 指明交付版本号。

## 6. 图表插入：还原还是重绘（references/figure-restore.md）

| 图中信息 | 处置 |
|-|-|
| 实验数据图且源数据表可得 | **可重绘**：按数据表重绘（可统一样式），图注注明 redrawn from Table X + 原图编号 |
| 实验数据图但无源数据（位图无法取数） | **只能引用原图**：pdfimages 提取或整页渲染裁剪，禁止目测取数重画 |
| 示意图/机制图 | 只能引用原图并注明 schematic；不得当实验数据展示 |
| 公式 | 原文为图片则按图片嵌入并注明；不凭记忆重打 |

## 7. 异常处理

| 异常 | 处置 |
|-|-|
| 论文缺图/图提取失败 | 整页渲染裁剪 + 注明来源页；加密 PDF 直接 partial 说明 |
| 位图无法取数 | 只引用原图；重绘请求登记 uncertainty 并说明拒绝理由 |
| 编辑后数字丢失/出现新数字 | deck_edit 警告逐条列出；确认取舍或补充来源后再重建 |
| 模板超出安全子集 | 具体 unsupported_*，partial/failed |
| 字体缺失 | font-discovery 查替代并记录；PPTX 保留原字体声明 |
| 页数超限 | merge/drop 压到上限内，被压内容移 backup；取舍写 changes.json |
| 导出失败（无 LibreOffice） | 交付 PPTX + render_failed 报告；不伪造预览 |
| 多轮后版本混乱 | versions 清单 + 逐轮 diff + result.json 指明交付版 |

## 8. 输入输出速查

| 项 | 内容 |
|-|-|
| 输入 | case.json、task.md、论文 PDF、（可选）模板/起始 deck、数据表、编辑指令 |
| 中间件 | ppt_ledger.vN.json、edit_ops.json、assets/、changes/diff/validation 报告 |
| 输出 | deck.vN.pptx、deck.vN.pdf、逐页预览、provenance.json、versions/ 记录、result.json |

## 9. 最小调用示例

`examples/minimal/`：**合成示例**（明确标注，非正式案例）：虚构短文 → v1 六页 deck →
一轮编辑（合并两页结果 + 换受众改写，数字/术语不变式通过）→ v2 deck + diff 记录。
附完整命令序列与异常自测。

## 10. 维护信息

- 版本 1.0.0（2026-11，Playground 周赛提交版）。依赖：Python ≥3.8 标准库；
  LibreOffice（office-renderer）用于真实渲染；python-pptx 为可选增强。
- 复用：styles/ 主题、edit-operations 规范、页面骨架、检查脚本可直接复用。
- 已知边界：文字改写的语言质量由 Agent 负责，脚本保证结构与不变式；stdlib 构建器
  仅支持经核验的安全模板子集；不做占位符级填充，复杂模板失败关闭。
