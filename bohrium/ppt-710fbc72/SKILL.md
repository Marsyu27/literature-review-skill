---
name: template-fit-studio
description: >-
  学术 PPT 模板清点与安全适配：纯标准库检查母版、版式、主题色和主题字体；对单母版、
  单主题、标准 16:9、关系完整的模板，保留真实母版/版式/主题生成 deck。提供 title/content
  语义占位符版式时执行真实占位符填充（标题/正文写入对应 <p:ph>，几何取自版式，可核验）；
  图片页与无占位符版式回退 blank 安全子集。多母版、多主题、非 16:9、断链、宏或外部依赖失败关闭。
---

# template-fit-studio：模板清点、边界声明与可核验交付

## 1. 适用范围与能力边界

本 Skill 可清点模板结构、生成无模板 scratch deck、检查现有 deck 的几何/字体/图片比例与模板关系，
并通过 LibreOffice 生成真实 PDF/PNG 预览。

**支持安全子集**：单母版、单主题、精确 12192000×6858000 EMU、presentation/master/
layout/notesMaster/theme 关系完整，且无宏与外部依赖。满足时以 `template-safe-subset`
模式保留真实母版、版式、主题及依赖。

**真实占位符填充**：模板含 title 版式（ctrTitle/subTitle）与 content 版式（title+body）
时，标题页与无图内容页的文本写入对应 `<p:ph>` 占位符（几何取自版式占位符，可逐页核验），
`verification.semantic_content_placeholder_filling=true`；这是真实继承而非近似声明。
**带图内容页**回退 blank 安全子集（图片不作占位符填充，避免变形，且不残留空占位符提示）；
无占位符版式的模板整体回退 blank 子集。

全部脚本仅依赖 Python 3 标准库；LibreOffice 与 Poppler 用于真实渲染和页数核验。

## 2. 强制规则

1. **暂不支持即拒绝**：不自动映射复杂版式、不宣称 placeholder-faithful、不输出伪造成功产物。
2. **论文即事实**：全部可见文本数字由 data_claims 覆盖；每项 `source.file/page/quote` 非空。
3. **不压字号硬塞**：文本溢出通过缩文案、拆页或移 backup 解决；交付级布局问题禁止 completed。
4. **图片等比缩放**：变形、来源缺失或失效均不得静默通过。
5. **真实渲染**：PPTX/PDF/PNG 页数一致，预览必须来自本次生成；旧文件不得冒充产物。
6. **编辑不变式**：未编辑页及其图元、来源、备注、关系和媒体的规范化哈希必须保持不变；
   未声明变更与未知操作一律拒绝。

## 3. 路径约定

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与 output_contract，先读 |
| `/input/` 其他文件 | 论文、模板/起始 deck、数据与图片 |
| `/skills/weekly-skill/` | scripts、styles、references、examples |
| `/app/work/` | template_map、ppt_ledger、assets 与中间报告 |
| `/app/output/` | 实际产物、报告、result.json、result_check.json |

## 4. 工作流

### 阶段 0：读取契约并判断是否要求模板

读取 case/task，识别模板是否必需。抽取论文文字与图片，建立 `/app/work/assets`。
随后立即运行 `workflow_checkpoint.py --case /input/case.json --work-dir /app/work --output-dir /app/output --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint"`。
中间不重复调用；主产物、报告和预览齐备后在交付阶段统一登记一次。

### 阶段 1：模板清点

```bash
python3 /skills/weekly-skill/scripts/tpl_inspect.py \
  --template /input/<模板>.pptx --report /app/work/template_map.json
```

报告母版、版式、占位符、主题色、主题字体与页面尺寸。清点不等于继承，也不证明可自动适配。

### 阶段 2：建立并校验页级台账

```bash
python3 /skills/weekly-skill/scripts/ppt_ledger.py validate \
  --ledger /app/work/ppt_ledger.json --assets /app/work/assets \
  --report /app/work/ledger_report.json
```

`validate` 通过后**不要**再跑下面的修复步骤（省预算）。仅当它报出对应问题时按需执行，随后改用修复稿复验：

```bash
# 仅当报错为数字缺 source.file/page/quote 时
python3 /skills/weekly-skill/scripts/ppt_ledger.py repair \
  --ledger /app/work/ppt_ledger.json --assets /app/work/assets \
  --repaired-ledger /app/work/ppt_ledger.repaired.json \
  --report /app/work/numeric_repair_report.json
# 仅当 bullets 超 6 条或单条过长时；案例给定页数上限必须传 --max-slides，
# 工具保证绝不因插入 backup 页突破上限（放不下则保留原文并如实 unresolved）
python3 /skills/weekly-skill/scripts/layout_repair.py \
  --ledger /app/work/ppt_ledger.repaired.json \
  --out /app/work/ppt_ledger.layout.json \
  --report /app/work/layout_repair_report.json \
  --max-slides <案例页数上限>
```

后续 `pptx_build.py`/`deck_check.py` 一律使用最终修复稿（如 `ppt_ledger.layout.json`）。

全部可见文本数字必须匹配同页 data_claim 的数值、单位与引文；缺 source.file/page/quote 即 exit 2。

### 阶段 3A：指定模板时安全适配或失败关闭

```bash
python3 /skills/weekly-skill/scripts/pptx_build.py \
  --ledger /app/work/ppt_ledger.json --assets /app/work/assets \
  --out /app/output/deck.pptx --template /input/<模板>.pptx \
  --report /app/output/build_report.json
```

满足安全子集时生成 deck.pptx，build_report 记录 selected layout/master/theme、theme_adaptation、
保留部件哈希和继承验证；提供 title/content 占位符版式时另记录 placeholder_layouts 与
`semantic_content_placeholder_filling=true`。随后必须运行 tpl_inspect/tpl_check 与真实渲染。
不满足时返回具体 `unsupported_*`/exit 2，不生成 PPTX；result 只能 partial/failed 并写 limits。
不得把文本框排布称为占位符级继承。

### 阶段 3B：任务明确无模板时 scratch 构建

```bash
python3 /skills/weekly-skill/scripts/pptx_build.py \
  --ledger /app/work/ppt_ledger.json \
  --style /skills/weekly-skill/styles/academic_light.json \
  --assets /app/work/assets --out /app/output/deck.pptx \
  --strict-layout --report /app/output/build_report.json
```

每次构建写 `<out>.pptx.fingerprint.json`，覆盖 ledger、样式/布局、字体、源数据/图片、构建器和
渲染器版本。PPTX ZIP 固定 1980-01-01 时间戳、条目字典序，同输入跨进程字节一致。

### 阶段 4：现有 deck 的模板与一致性检查

```bash
python3 /skills/weekly-skill/scripts/tpl_check.py \
  --pptx /app/output/deck.pptx --style /skills/weekly-skill/styles/academic_light.json \
  --report /app/output/tpl_report.json --strict-layout
```

检查标题几何、页脚、页码、字号、图片比例、越界与重叠。若核验既有模板 deck，可额外传
`--template`；该检查只报告证据，不证明构建器支持自动适配。

### 阶段 5：真实渲染

```bash
python3 /skills/weekly-skill/scripts/deck_check.py \
  --pptx /app/output/deck.pptx --ledger /app/work/ppt_ledger.json \
  --out-prefix /app/output/deck --report /app/output/deck_report.json --strict-layout
```

在全新临时目录渲染并原子发布；PPTX/PDF/PNG 页数一致且页码连续，默认全部页。
转换失败或工具缺失为 render_failed，旧文件不计入本次产物。

### 阶段 6：结果组装与门禁

```bash
# 主产物完成后统一登记一次；enhanced 自动登记 output 下实际产物
python3 /skills/weekly-skill/scripts/workflow_checkpoint.py \
  --case /input/case.json --work-dir /app/work --output-dir /app/output \
  --stage enhanced --report /app/work/checkpoint_registered.json
# work 中额外交付文件在同一登记命令以 --file 补充
# 最后一次命令完成组装和独立 result_check，不再单独运行门禁
python3 /skills/weekly-skill/scripts/make_result.py \
  --case /input/case.json --output-dir /app/output --work-dir /app/work \
  --status completed --source paper.pdf
# 语义字段用 --set FIELD=JSON；证据不足改 partial --limits "..."
```

output_contract 缺字段、错 case_id、失败报告冒充 completed、交付级布局问题、partial/failed 无 limits 均阻止交付。
`checks` 缺摘要字段或条目会从真实报告派生，不再阻断；声明值与报告矛盾仍阻断。
模板不支持时允许诚实的 partial，但不允许 completed。

## 5. 异常处理

| 情形 | 处置 |
|-|-|
| 含 title/content 占位符版式的安全模板 | 真实占位符填充（标题/正文入 `<p:ph>`，几何取版式，可核验）；图片页回退 blank |
| 仅 blank/无占位符版式的安全模板 | blank 安全子集：保留母版/版式/主题，每页引用 blank 版式，显式文本框 |
| 多母版/多主题/非16:9/断链/宏/外部依赖 | 具体 unsupported_*，partial/failed；不自动适配 |
| 无模板且允许 scratch | 使用 styles 预设并真实构建 |
| 字体缺失/缺字 | 缺字为交付阻断；普通字体替换保留 warning |
| 图片或来源失效 | 台账报错；不放占位图、不编造来源 |
| 无 LibreOffice/Poppler | render_failed，保留真实 PPTX，不伪造 PDF/PNG |
| 未编辑页图元或来源变化 | 编辑不变量报错，exit 2 |

## 6. 合成示例

`examples/minimal/` 使用 `make_example_template.py` 现场生成合成模板，展示安全子集的真实继承、
主题适配、确定性构建和渲染；另以多母版、4:3、断链等变异验证失败关闭。

版本 2.2.0（2026-12）：在核验的安全子集上新增真实占位符填充——title/content 语义占位符版式
的标题/正文写入对应 `<p:ph>`（几何取自版式占位符，可逐页核验），图片页与无占位符模板回退
blank 子集；多母版、多主题、非 16:9、断链、宏、外部依赖仍 fail closed。
