---
name: template-fit-studio
description: >-
  学术 PPT 模板与格式适配：先用纯标准库清点模板的母版/版式/占位符/主题色与主题字体
  （继承关系可查），把论文内容按台账生成进模板并自动将角色色带映射到模板 accent 色、
  继承模板字体（不把模板风格覆盖掉），版心在固定约束内排布（可解释的字号与间距阶梯、
  溢出估算、不压到不可读字号），图表等比缩放防拉伸（拉伸即报错），整册批量一致性
  （标题几何/页脚/页码/字号阶梯/主题色符合性）自动核验，LibreOffice 真实渲染逐页预览。
  适用于论文+指定模板 → 可编辑 pptx+PDF 的完整流程与既有 deck 的模板重排；
  不适用于模板设计本身、论文精读、数据可视化算法。
  Use when the task is to fit a paper into a given PPT template: inspect master/layout/
  placeholder inheritance, adapt theme colors and fonts instead of overriding them,
  enforce layout constraints and a font-size ladder, keep figure aspect ratios, verify
  batch consistency across the deck, and render real PDF/PNG previews.
---

# template-fit-studio：真实套用模板、整册一致可查的格式适配

## 1. 用途与适用条件

模板适配的失败不是"生成不出 PPT"，而是：原文粘进默认模板、母版版式并未真正继承；
溢出靠压字号硬塞；图表被拉伸变形、图号与引用错位；只修好封面和前三页；
导出后字体替换、图片丢失。本 Skill 把"模板是否被真实套用"做成**可核验**的链路：
模板清点（继承关系可查）→ 主题自适应（色带映射模板 accent 色、继承模板字体）→
版式约束（字号阶梯 + 溢出估算 + 等比缩放）→ **整册批量一致性自动核验** → 真实渲染逐页预览。

**适用**：论文/材料 + 指定模板（或起始 deck）→ 可编辑 pptx + PDF；既有 deck 的模板重排。
**不适用**：模板设计本身、论文精读、数据可视化算法、学术写作润色。

运行环境假定：平台预装 scientific-python（Python 3）、pdf-text-tool、pdf-render-tool、
office-renderer、font-discovery。全部脚本**仅依赖 Python 3 标准库**；
LibreOffice 用于真实渲染；python-pptx 为可选增强（占位符级填充）。

## 2. 铁律（不可违反）

1. **模板优先**：母版、版式、主题色、主题字体必须真实继承（tpl_inspect/tpl_check 可查）；
   角色色带等强调色映射到模板 accent 色，不引入模板外的新配色（off-theme 即列出）。
2. **不压字号硬塞**：溢出用缩文案、拆页、移 backup 解决；字号只能取字号阶梯内的值
   （tpl_check 核验），不得低于阶梯下限。
3. **图表不变形**：一律等比缩放进容器；形状纵横比与图片纵横比偏差 >2% 即报错。
4. **整册一致**：标题栏几何、页脚证据行、页码、字号阶梯在全部页面统一
   （只修封面前几页 = 失败，tpl_check 逐页核验）。
5. **论文即事实、诚实交付**：数字/单位/图号与源一致（页级证据映射）；
   真 PPTX + 真实渲染预览；占位符缺失、字体缺失、图源失效、导出失败分别记录。

## 3. 运行目录约定（Harbor 执行时）

| 路径 | 用途 |
|-|-|
| `/input/case.json`、`/input/task.md` | 案例输入与 output_contract，**先读**：模板文件、受众/时长/页数、格式要求 |
| `/input/` 其余文件 | 论文 PDF、**模板/起始 deck PPTX**、数据表 |
| `/skills/weekly-skill/` | 本 Skill（scripts/、styles/、references/、examples/） |
| `/app/work/` | 中间件：template_map.json、ppt_ledger.json、assets/、各报告 |
| `/app/output/` | 交付：deck.pptx、deck.pdf、逐页预览、tpl_report、provenance/changes、result.json |

## 4. 标准工作流（八个阶段）

### 阶段 0：读输入、定契约
读 case.json；抽取论文全文与图表（pdfimages/pdf-render-tool，按 `fig2_p4.png` 命名）。

### 阶段 1：模板清点（继承关系可查）
```bash
python3 /skills/weekly-skill/scripts/tpl_inspect.py \
  --template /input/<模板>.pptx --report /app/work/template_map.json
```
读出：母版/版式清单与类型、**每个版式的占位符**（类型/idx/几何）、主题色板与主题字体、
页面尺寸。据此决定内容页走哪个版式、占位符缺失时的替代方案（references/template-mapping.md）。
无模板时跳过，用 styles/ 预设。

### 阶段 2：页级台账
写 `ppt_ledger.json`（schema 见 references/spec-schema.md；每页主张、要点页码来源、
图表、data_claims、讲稿备注），校验：
```bash
python3 /skills/weekly-skill/scripts/ppt_ledger.py validate \
  --ledger /app/work/ppt_ledger.json --assets /app/work/assets --report /app/work/ledger_report.json
```

### 阶段 3：主题自适应生成
```bash
python3 /skills/weekly-skill/scripts/pptx_build.py \
  --ledger /app/work/ppt_ledger.json --style /skills/weekly-skill/styles/academic_light.json \
  --assets /app/work/assets --out /app/output/deck.pptx \
  --template /input/<模板>.pptx --report /app/output/build_report.json
```
模板模式：**读取模板主题色板，把角色色带映射到 accent1–6，继承模板主题字体**，
保留模板母版/版式重打包（build_report.json 记录 theme_adaptation 明细）；
占位符级填充在 python-pptx 可用时优先，否则主题级适配并记录降级。
**编辑任务**：改台账重跑即复跑同一版式；changes.json 记录修改。

### 阶段 4：批量一致性与模板符合性核验
```bash
python3 /skills/weekly-skill/scripts/tpl_check.py \
  --pptx /app/output/deck.pptx --style /skills/weekly-skill/styles/academic_light.json \
  --template /input/<模板>.pptx --report /app/output/tpl_report.json
```
核验：**版式继承**（每页引用的版式来自模板）、**主题色符合**（无模板外配色）、
**整册一致**（标题栏几何统一、页脚全覆盖、页码连续）、**字号阶梯**、
**图表纵横比**（拉伸即 fail）、**字体与模板主题一致**。

### 阶段 5：渲染预览
```bash
python3 /skills/weekly-skill/scripts/deck_check.py \
  --pptx /app/output/deck.pptx --ledger /app/work/ppt_ledger.json \
  --out-prefix /app/output/deck --report /app/output/deck_report.json
```
结构校验 + LibreOffice 真实转 PDF + 逐页 PNG 预览 + 字体检查；
无 LibreOffice 如实记录 render_failed。

### 阶段 6：人工核版
逐页看预览：溢出、崩版、字体替换、图注错配、主题是否真实套用。

### 阶段 7：溯源与交付
`provenance.json`（页级证据映射全表）+ `changes.json`（修改记录）+
`result.json`（含 case_id 与 output_contract 全部字段；references/result-contract.md）。

## 5. 输入输出速查

| 项 | 内容 |
|-|-|
| 输入 | case.json、task.md、论文 PDF、**模板/起始 deck**、数据表 |
| 中间件 | template_map.json、ppt_ledger.json、assets/、ledger/build/tpl/deck 四份报告 |
| 输出 | deck.pptx、deck.pdf、逐页预览、provenance.json、changes.json、result.json |

## 6. 异常处理

| 异常 | 处置 |
|-|-|
| 模板缺版式/占位符不足 | template_map 记录缺口；内容以文本框排布并记录降级（tpl_check 仍可核验主题与一致性） |
| 起始 deck 需保留其内容 | template 模式保留母版/主题/媒体重建内容页；旧页处理方式写 changes.json |
| 文本框溢出 | 构建器行数估算警告；缩文案/拆页/移 backup，**不压字号**（阶梯下限 9pt 页脚除外） |
| 字体缺失 | font-discovery 查替代并记录；PPTX 保留模板字体声明；tpl_check 报告与模板字体差异 |
| 图表源文件失效 | 台账校验报错；重新提取或登记 uncertainty，不放占位图 |
| 矢量图与位图混排 | 位图按原图嵌入；矢量图由 pdf-render-tool 按页渲染后嵌入，记录来源页 |
| 主题色板读取失败 | 保留 styles/ 预设并在 build_report 记录；tpl_check 以预设为基准核验 |
| 无 LibreOffice / 导出失败 | 交付 PPTX + render_failed 报告；不伪造预览 |

## 7. 最小调用示例

`examples/minimal/`：**合成示例**（明确标注，非正式案例）：`make_example_template.py`
现场生成一个带独特主题（酒红 accent + Georgia 字体）的合成模板 → 模板清点 →
台账校验 → 主题自适应构建（色带自动变酒红）→ tpl_check 批量一致性核验 → 真实渲染预览。
附完整命令序列与异常自测。

## 8. 维护信息

- 版本 1.0.0（2026-11，Playground 周赛提交版）。依赖：Python ≥3.8 标准库；
  LibreOffice（office-renderer）用于真实渲染；python-pptx 为可选增强。
- 复用：template-mapping 适配规范、layout-rules 字号与间距阶梯、tpl_inspect/tpl_check
  检查脚本可直接复用到任意模板。
- 已知边界：stdlib 构建器对任意模板做**主题级**适配（母版/主题/版式继承 + 色带映射），
  占位符级逐一填充需 python-pptx；多母版模板取第一个主题，复杂版式族在 template_map
  中如实列出由 Agent 选择。
