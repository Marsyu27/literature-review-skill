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

# 阶段 5：导出合规检查 + 真实导出（渲染器自动探测）
python3 $SKILL/scripts/export_check.py \
  --svg $O/figure_editable.svg --out-prefix $O/figure \
  --formats pdf,png --dpi 300 --font Arial \
  --target-width-mm 178 --report $O/export_report.json

# 阶段 6：预览（PDF 导出件 → PNG，使用 pdf-render-tool）
pdftoppm -png -r 150 -singlefile $O/figure.pdf $O/preview_figure
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `figure_editable.svg` | 分层 SVG：5 个 `layer-*` 分组，4 个 `node-*`，4 条带 `data-source` 的边 |
| `figure.pdf` / `figure.png` | 由探测到的渲染器真实导出；`export_report.json` 记录检查项与渲染器 |
| `chart.svg/.pdf/.png` + `chart.mapping.json` | 图例 2 项，严格对应 CSV 的 `condition` 列两个取值 |
| `preview_figure.png` | 由 `figure.pdf` 经 pdftoppm 渲染的预览 |
| `result.json` | 按 references/result-contract.md 组装，`status` 取决于真实检查结果 |

## 异常自测（可选）

- 把 `figure_spec.example.json` 中某条边的 `kind` 改成 `promote` → svg_schematic.py 报未知 kind 并列出受控词表。
- 把台账里 `R2` 的 `to` 改成未登记的 `E99` → ledger.py 校验失败（exit 2）。
- 把 `chart_spec.example.json` 的 `colors` 删掉一个系列 → chart_from_data.py 报图例-数据不一致。
