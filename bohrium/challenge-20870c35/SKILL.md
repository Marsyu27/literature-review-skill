---
name: talk-content-studio
description: >-
  学术汇报内容组织：把报告目标转成可检查目标（据此定页数/时长/结论强度），按听众先验与关注点
  决定背景比例与术语解释范围，在"问题—方法—结果—结论"主骨架上规划叙事顺序（非按论文目录搬运），
  每页唯一主张并标注证据强度（strong/moderate/preliminary 且强制校准），预判机制/数据/对照/局限
  四类追问并准备页码可引用的回答要点与备用页；最终产出真可编辑 PPTX（纯标准库构建器）+
  讲稿备注 + LibreOffice 真实渲染逐页预览。适用于组会/答辩/评审/合作汇报的内容组织与交付；
  不适用于论文精读、学术写作成稿、科研绘图素材生产。
  Use when the task is to organize academic presentation content: checkable report goals,
  audience adaptation, narrative ordering on the evidence spine, per-slide claims with
  calibrated evidence strength, Q&A preparation with backup slides, and delivery as an
  editable PPTX with speaker notes and real rendered previews.
---

# talk-content-studio：目标—听众—叙事—重点—问答闭环的汇报内容组织

## 1. 用途与适用条件

学术汇报不是把论文压缩一遍：同一份研究，组会讲方法与进度、答辩讲创新点与边界、
评审讲结论与证据强度。本 Skill 把"内容组织"做成可检查的闭环：**报告目标**（可检查）→
**听众画像**（背景比例/术语范围/证据深度）→ **叙事顺序**（主骨架上的取舍铺垫）→
**页级重点**（一页一主张 + 证据强度标注）→ **问答准备**（可引用的回答要点 + 备用页），
最终交付可编辑 PPTX、讲稿备注与真实渲染预览。

**适用**：从已有论文/材料到可讲页面的组织与交付（含问答预演）。
**不适用**：论文精读、学术写作成稿、科研绘图素材生产（由相邻课题承担）。

运行环境假定：平台预装 scientific-python（Python 3）、pdf-text-tool、pdf-render-tool、
office-renderer、font-discovery。核心构建器**仅依赖 Python 3 标准库**；
LibreOffice 用于真实渲染；模板仅支持单母版/单主题/标准16:9/安全非内容版式，超范围失败关闭。

## 2. 铁律（不可违反）

1. **每个论断可定位**：页面上的每个论断、每个数字都能在源材料找到页码级出处；
   图表引用编号与正文一致；不按印象取整。
2. **叙事服务于听众与时长**：叙事顺序按"问题—方法—结果—结论"主骨架组织，不按论文目录
   逐节搬运；背景比例服从听众上限（校验器强制）。
3. **结论强度与证据匹配**：每页主张标注 strong/moderate/preliminary；
   strong 必须有已登记数据或测量图支撑，preliminary 必须同时写明局限——校验器强制校准。
4. **问答有备而来**：机制、数据、对照、局限四类追问全覆盖；回答要点页码可引用、
   数字与页内口径一致；追问指向的备用页真实存在。
5. **可编辑优先、诚实交付**：真 PPTX + 真实渲染预览；缺图、分辨率不足、公式符号丢失、
   模板冲突、字体缺失、导出失败分别记录；取舍过程留痕可复核。

## 3. 运行目录约定（Harbor 执行时）

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与 output_contract，**先读**：报告目标、听众、时长、页数、模板 |
| `/input/` 其余文件 | 论文 PDF、（可能的）模板/起始 deck、数据表 |
| `/skills/weekly-skill/` | 本 Skill（scripts/、styles/、references/、examples/） |
| `/app/work/` | 中间件：talk_ledger.json、assets/（论文图表）、校验报告 |
| `/app/output/` | 交付：deck.pptx、deck.pdf、逐页预览、provenance/changes、result.json |

## 4. 标准工作流（七个阶段）

### 阶段 0：读输入、定目标与听众
读 case.json：报告目标、受众、时长、页数上限、模板要求。抽取论文全文与图表
（pdfimages/pdf-render-tool，按 `fig2_p4.png` 命名）。**先交最小完整 deck，再迭代**。
立即运行 `workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint"` 建立 partial 脚手架；
中间不重复调用，主产物、报告和预览齐备后在交付阶段统一登记一次。

### 阶段 1：内容组织台账
按 references/talk-design.md 与 audience-profiles.md 写 `/app/work/talk_ledger.json`
（schema 见 references/spec-schema.md）：
- `meta.goal`：可检查的目标陈述 + 1–3 条成功判据；
- `meta.audience`：类型（reviewers/defense/group/collaborators/mixed/public）+ 关注点；
- `slides[]`：主骨架页序、每页唯一主张、`strength` 证据强度、要点页码来源、讲稿备注；
- `qa[]`：机制/数据/对照/局限四类追问 + 页码可引用回答要点 + `backup_slide` 备用页；
- backup 页放细节（不占主叙事时长）。
校验：

```bash
python3 /skills/weekly-skill/scripts/talk_ledger.py validate \
  --ledger /app/work/talk_ledger.json --assets /app/work/assets \
  --report /app/work/talk_ledger_report.json
```

`validate` 通过后**不要**再跑下面的修复步骤（省预算）。仅当它报出对应问题时才按需执行，
随后改用修复稿复验：

```bash
# 仅当报错为数字缺 file/page/quote 时
python3 /skills/weekly-skill/scripts/talk_ledger.py repair \
  --ledger /app/work/talk_ledger.json --assets /app/work/assets \
  --repaired-ledger /app/work/talk_ledger.repaired.json \
  --report /app/work/numeric_repair_report.json
# 仅当 bullets 超 6 条或单条过长时；给定页数上限必须传 --max-slides，
# 工具保证绝不因插入 backup 页而突破上限（放不下则保留原文并如实 unresolved）
python3 /skills/weekly-skill/scripts/layout_repair.py \
  --ledger /app/work/talk_ledger.repaired.json \
  --out /app/work/talk_ledger.layout.json \
  --report /app/work/layout_repair_report.json \
  --max-slides <案例页数上限>
```

自动核对：全部可见文本数字必须被同页 data_claims 覆盖，且每个 data_claim 的
`source.file/page/quote` 非空、数值+单位与引文一致；未登记或单位改变均 exit 2。
目标/听众登记、**叙事主骨架顺序**、**背景比例与听众匹配**、**证据强度校准**、
页码证据、**问答四类覆盖与备用页存在性**、备注重叠、数字口径一致。

### 阶段 2：版式与模板边界
无模板：选 `styles/` 预设；安全模板子集可加 `--template`：单母版/单主题/标准16:9、
含 blank/无内容占位符版式且关系完整、无宏/外部依赖。保留真实母版/版式/主题，
不做占位符级填充；超范围 unsupported_*/exit 2，结果 partial/failed。
python-pptx 可用时走占位符级适配，否则主题级重打包并记录降级。

### 阶段 3：生成可编辑 PPTX
```bash
python3 /skills/weekly-skill/scripts/pptx_build.py \
  --ledger /app/work/talk_ledger.json \
  --style /skills/weekly-skill/styles/academic_light.json \
  --assets /app/work/assets --out /app/output/deck.pptx \
  [--template /input/<模板>.pptx] --report /app/output/build_report.json  # 仅安全子集
```
角色色带、左文右图、页脚证据行、讲稿备注页；backup 页灰色标识。
**编辑任务**：修改台账后重跑即复跑同一版式；changes.json 记录修改。

### 阶段 4：渲染预览与导出检查
```bash
python3 /skills/weekly-skill/scripts/deck_check.py \
  --pptx /app/output/deck.pptx --ledger /app/work/talk_ledger.json \
  --out-prefix /app/output/deck --report /app/output/deck_report.json
```
结构校验 + LibreOffice 真实转 PDF + 逐页 PNG 预览 + 字体检查；
LibreOffice 不可用如实记录 render_failed，不伪造预览。渲染在全新临时目录完成并原子发布；
PPTX/PDF/PNG 页数一致且连续，默认全量渲染，旧文件不得计为本次产物。

### 阶段 5：人工核版
逐页看预览：溢出、崩版、字体替换、图注错配、备注缺失。

### 阶段 6：溯源与取舍记录
`provenance.json`：每页 → 论断/图/数据 → 页码与编号（页级证据映射全表）；
`changes.json`：取舍记录（哪些内容未上页、为什么、移入哪张备用页）——
"从源材料到成稿的取舍过程能否被他人复核"是本题的判据之一。

### 阶段 7：交付 result.json
含 `case_id` 与 output_contract **全部原始字段**；模板见 references/result-contract.md。
主产物完成后统一登记一次：
`python3 /skills/weekly-skill/scripts/workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage enhanced --report /app/work/checkpoint_registered.json`。
`enhanced` 自动登记 output 下实际产物；work 中额外交付文件在同一命令以 `--file` 补充。
最后只运行 `python3 /skills/weekly-skill/scripts/make_result.py --case /input/case.json --output-dir /app/output --work-dir /app/work --status completed --source paper.pdf`。
该命令继承登记内容、派生 `checks` 并自动运行一次 `result_check.py`，非零退出码阻止交付，无需再单独调用门禁。
语义字段用 `--set FIELD=JSON` 补充，证据不足时改 `partial --limits "..."`；报告族配置见 references/result-check-config.json。
缺失摘要字段不阻断，声明与真实报告矛盾仍阻断。
构建与 deck 检查支持 `--strict-layout`；越界、缺字形、文本裁切、图例不一致和重叠进入 delivery_errors，
严格模式 exit 2，result_check 始终禁止其标 completed；普通美学建议仍为 warning。
构建指纹覆盖 ledger、样式/布局、字体、源数据/图片、模板原始字节、构建器及渲染器版本；
PPTX ZIP 固定 1980-01-01 时间戳、条目字典序，同输入跨进程字节一致，deck_check 核验字节与指纹。

## 5. 输入输出速查

| 项 | 内容 |
|-|-|
| 输入 | case.json、task.md、论文 PDF、（可选）模板/起始 deck、数据表 |
| 中间件 | talk_ledger.json、assets/、talk_ledger_report.json、build_report.json |
| 输出 | deck.pptx、deck.pdf、逐页预览、provenance.json、changes.json、deck_report.json、result.json |

## 6. 异常处理

| 异常 | 处置 |
|-|-|
| 案例未给报告目标/听众 | 按 task.md 与材料推断最保守设定（mixed 听众），推断依据写 result.json |
| 论文缺图/图分辨率不足 | 整页渲染裁剪 + 注明来源页与分辨率限制；不放大到失真 |
| 公式或符号丢失（提取失败） | 按原文图片嵌入并注明"公式为原文图片，未转写" |
| 证据不足以支撑强结论 | strength 降为 moderate/preliminary 并在页上/备注写明局限——不得硬撑 |
| 模板超出安全子集 | 具体 unsupported_*，partial/failed |
| 页数超限 | 细节移 backup 页（不占主叙事）；取舍写 changes.json |
| 问答无法预判（材料太薄） | qa[] 至少覆盖四类各一条，答案要点只引用材料中真实存在的内容 |
| 无 LibreOffice / 导出失败 | 交付 PPTX + render_failed 报告；不伪造预览 |

## 7. 最小调用示例

`examples/minimal/`：**合成示例**（明确标注，非正式案例）：虚构短文 → 评审听众 8 分钟版
台账（目标/听众/强度标注/四类问答 + 1 张备用页）→ 校验 → 构建 → 真实渲染预览。
附完整命令序列与异常自测。

## 8. 维护信息

- 版本 1.0.0（2026-11，Playground 周赛提交版）。依赖：Python ≥3.8 标准库；
  LibreOffice（office-renderer）用于真实渲染；python-pptx 为可选增强。
- 复用：audience-profiles 听众画像、talk-design 组织规则、页骨架、检查脚本可直接复用。
- 已知边界：问答质量与叙事文采由 Agent 负责，校验器保证结构与口径一致；
  仅支持经核验的安全模板子集；不做占位符级填充，复杂模板失败关闭。
