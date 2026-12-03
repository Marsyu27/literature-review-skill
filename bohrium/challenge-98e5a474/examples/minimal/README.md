# 最小调用示例（合成示例，非正式案例）

> **声明**：本目录所有内容均为演示接口而编造的**合成示例**（分子名、数值、来源均为虚构），
> 仅用于说明输入、调用方式与产物形态，**不是**正式测试案例，也不代表任何正式案例结果。

## 示例场景

虚构材料 `materials.mock.md` 陈述：配体 ExampleLigand 结合受体 ExampleR（结合），
ExampleR 激活激酶 ExampleK（激活），ExampleK 抑制转录因子 ExampleT（抑制），
ExampleT 由胞质转运入核（转运）。另附虚构数据表 `data.example.csv`。

## 完整命令序列

```bash
SKILL=/skills/weekly-skill          # 本地调试时替换为本仓库根目录
W=/app/work; O=/app/output          # 本地调试时替换为任意目录

# 阶段 1：校验台账（台账由 Agent 阅读材料后手工编写）
python3 $SKILL/scripts/ledger.py validate \
  --ledger $SKILL/examples/minimal/ledger.example.json \
  --spec $SKILL/examples/minimal/figure_spec.example.json \
  --report $W/ledger_report.json

# 阶段 3：生成可编辑分层 SVG
python3 $SKILL/scripts/svg_schematic.py \
  --spec $SKILL/examples/minimal/figure_spec.example.json \
  --out $O/figure_editable.svg --warnings-out $W/svg_warnings.json

# 阶段 4：由真实数据表生成图表（图例仅来自数据）
python3 $SKILL/scripts/chart_from_data.py \
  --spec $SKILL/examples/minimal/chart_spec.example.json \
  --data $SKILL/examples/minimal/data.example.csv \
  --out-prefix $O/chart

# 阶段 5 之前：用最终 spec 强制复验（有 error 时禁止导出；报告写入 result.json 的 checks.spec）
python3 $SKILL/scripts/ledger.py validate \
  --ledger $SKILL/examples/minimal/ledger.example.json \
  --spec $SKILL/examples/minimal/figure_spec.example.json \
  --report $W/spec_report.json

# 阶段 5：导出合规检查 + 真实导出（渲染器自动探测）
python3 $SKILL/scripts/export_check.py \
  --svg $O/figure_editable.svg --out-prefix $O/figure \
  --formats pdf,png --dpi 300 --font Arial \
  --target-width-mm 178 --report $O/export_report.json

# 阶段 6：预览（PDF 导出件 → PNG，使用 pdf-render-tool）
pdftoppm -png -r 150 -singlefile $O/figure.pdf $O/preview_figure

# 阶段 7：组装 result.json 后的交付门禁（非零退出码即阻止交付）
python3 $SKILL/scripts/result_check.py \
  --case $SKILL/examples/minimal/case.mock.json --result $O/result.json \
  --work-dir $W --report $O/result_check.json
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `figure_editable.svg` | 分层 SVG：5 个 `layer-*` 分组，4 个 `node-*`，4 条带 `data-source` 的边 |
| `figure_editable.svg.fingerprint.json` / `chart.fingerprint.json` | 可复现性指纹（规范化 spec + 构建器版本；图表另含 CSV 字节哈希），stdout 同时打印 |
| `figure.pdf` / `figure.png` | 由探测到的渲染器真实导出；`export_report.json` 记录检查项与渲染器 |
| `chart.svg/.pdf/.png` + `chart.mapping.json` | 图例 2 项，严格对应 CSV 的 `condition` 列两个取值 |
| `preview_figure.png` | 由 `figure.pdf` 经 pdftoppm 渲染的预览 |
| `spec_report.json` | 导出前最后一次交叉校验报告；其 `valid/errors/warnings/vocabulary` 原样进入 result.json 的 `checks.spec` |
| `result.json` | 按 references/result-contract.md 组装，`status` 取决于真实检查结果 |
| `result_check.json` | 交付门禁报告：契约字段、文件存在性、checks 与实际报告一致性；非零退出码阻止交付 |

## 附：parallel 关系示例（v1.1）

`parallel_spec.example.json` 演示并列关系的两种表达：

```bash
python3 $SKILL/scripts/svg_schematic.py \
  --spec $SKILL/examples/minimal/parallel_spec.example.json \
  --out $O/parallel_editable.svg --warnings-out $W/parallel_warnings.json
```

- `BranchA → BranchB`（`kind: parallel`，默认）：同层并列、不画连线；把 BranchA 横向挪开后
  再跑一次，会得到"not on the same layer"的对齐警告。
- `BranchB → BranchC`（`route: "double"`）：两节点间画双实线；图例中 parallel 条目也是双实线符号。

## 附：几何版面 QA 示例（v1.3）

`layout_qa_spec.example.json`：A→C 的直线穿过中间节点 B，标签也压在 B 上。边设置
`avoid_nodes: true` 后构建器自动绕行并把标签移开：

```bash
python3 $SKILL/scripts/svg_schematic.py \
  --spec $SKILL/examples/minimal/layout_qa_spec.example.json \
  --out $O/layout_qa_editable.svg --warnings-out $W/layout_qa_warnings.json
```

报告会区分"输入布局穿越（将自动绕行/偏移）"与"绕行后仍失败"；删掉 `avoid_nodes`
再跑，可以看到 "crosses node(s) ['B']" 与标签碰撞的原始警告。

## 附：自动布局示例（v1.6）

`auto_layout_spec.example.json` 只声明两条泳道、五个实体与五条关系，不写任何坐标：

```bash
python3 $SKILL/scripts/svg_schematic.py \
  --spec $SKILL/examples/minimal/auto_layout_spec.example.json \
  --out $O/auto_layout_editable.svg --auto-layout --auto-fix \
  --warnings-out $W/auto_layout_warnings.json
```

预期粗排：Ligand → Receptor → Kinase/AltBranch（Kinase 与 AltBranch 因 parallel 同层），
Kinase 经虚线跨泳道到 Nucleus 的 Factor。自动布局只负责粗排，局部坐标仍需人工复核预览。

## 异常自测（可选）

- 图表数据完整性（v1.6）：把 CSV 中同一 `(x, series)` 重复一行 → 默认报 `duplicate_keys`
  并非零退出；显式加 `"aggregate": "mean"` 后才聚合；`categories` 中写一个不存在的类别 →
  `missing_categories` 警告；`series` 与多个 y 列同用时 → `ignored_y_columns` 警告。
- 断行：给节点一个无空格的超长中文 label → 按字符硬断且警告给出建议 w/h。

- 语义一致性（v1.2）：把 spec 中 R2（activate）边的 kind 改成 `inhibit` → 交叉校验报 kind 矛盾；
  把该边 from 改成 `lig` → 报端点实体不符；把节点 rec 的 label 改成 `WrongName` →
  报与实体名/别名不符；把 kin 的 sublabel 改成 `99 nM` → 报数值未在 data[] 登记
  （原示例 sublabel 的 `12.5 nM` 对应 D1，故能通过）。
- 把 `figure_spec.example.json` 中某条边的 `kind` 改成 `promote` → svg_schematic.py 报未知 kind 并列出受控词表。
- 把 `references/relation-kinds.json` 复制一份并删除其中的 `bind`，用 `--vocab` 指向该副本：
  ledger.py 对 `R1` 报"kind 不在词表"，svg_schematic.py 对同一条边报 unknown kind——
  两个脚本确实共用同一份词表。
- 把台账里 `R2` 的 `to` 改成未登记的 `E99` → ledger.py 校验失败（exit 2）。
- 把 `chart_spec.example.json` 的 `colors` 删掉一个系列 → chart_from_data.py 报图例-数据不一致。
