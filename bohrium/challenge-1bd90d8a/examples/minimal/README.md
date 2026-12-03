# 最小调用示例（合成示例，非正式案例）

> **声明**：本目录所有内容均为演示接口而编造的**合成示例**（数值、细胞系名均为虚构），
> 仅用于说明输入、调用方式与产物形态，**不是**正式测试案例，也不代表任何正式案例结果。

## 示例场景

虚构数据：`table1.example.csv`（两个细胞系 × 三个剂量 × n=3 的响应值与 SEM）、
`table2.example.csv`（处理/对照的时间进程）。目标：双面板图（a 分组柱图 + 误差线 + 显著性，
b 折线图），双栏 178 mm，600 dpi。

## 完整命令序列

```bash
SKILL=/skills/weekly-skill          # 本地调试替换为本仓库根目录
W=/app/work; O=/app/output          # 本地调试替换为任意目录
EX=$SKILL/examples/minimal

# 阶段 1：剖析两张源表
python3 $SKILL/scripts/data_profile.py --data $EX/table1.example.csv --report $W/profile1.json
python3 $SKILL/scripts/data_profile.py --data $EX/table2.example.csv --report $W/profile2.json

# 阶段 1b（可选）：传入绘图上下文，检测重复键/缺失类别/被忽略数值列/误差列一致性，
# 并给出 recommended_spec_fields 与 figure_note 建议（仅陈述表中事实，不编造统计量）
python3 $SKILL/scripts/data_profile.py --data $EX/table1.example.csv --report $W/profile1.json \
  --chart grouped_bar --x dose --y response --series cell_line --error sem \
  --expected-categories 0,10,100
# → 该合成表每个 (dose, cell_line) 有 n=3 重复行且 sem 列一致，
#   故建议 {"aggregate": "mean"}；figure_note 建议：
#   "Bars show mean of n=3 replicates; error bars show precomputed SEM from column 'sem'."
#   重复 XY 数据不会建议静默取均值，而是建议 scatter 展示独立重复点。

# 人工核对后编写 data_map（示例已给出 data_map.example.json）

# 阶段 3：生成双面板图 + 行级映射
python3 $SKILL/scripts/chart_build.py \
  --spec $EX/chart_spec.example.json --data-dir $EX --out-prefix $O/figure

# 阶段 4：标注校验
python3 $SKILL/scripts/annotate_check.py \
  --spec $EX/chart_spec.example.json --data-dir $EX \
  --mapping $O/figure.mapping.json --report $O/annotation_report.json

# 阶段 5：导出合规 + 真实预览
python3 $SKILL/scripts/export_check.py \
  --svg $O/figure.svg --out-prefix $O/figure --formats pdf,png \
  --dpi 600 --font Arial --target-width-mm 178 --report $O/export_report.json
pdftoppm -png -r 150 -singlefile $O/figure.pdf $O/preview_figure
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `figure.svg/.pdf/.png` | 双面板图；SVG 文字可编辑、PDF 字体嵌入、PNG 600 dpi |
| `figure.mapping.json` | panel a 两系列各 3 根柱 → 源表行号；panel b 两系列各 4 点 → 行号 |
| `annotation_report.json` | 图例-系列一致、误差列存在、n=3 与行数一致、轴带单位等 |
| `export_report.json` | 良构/文字/线宽/栏宽/字体检查与真实渲染器记录 |
| `preview_figure.png` | 由 figure.pdf 真实渲染的预览 |

## 异常自测（可选）

- 把 chart_spec 的 `colors` 删掉一个系列 → chart_build.py 报图例-数据不一致（硬错误）。
- 把 `y` 改成不存在的列名 → chart_build.py 报缺列；annotate_check.py 亦报 fail。
- 把 `n_note` 改成 "n = 5" → annotate_check.py warn：声明 n 与每组行数不符。
- 在数据表某格留空 → 该行记入 mapping 的 `skipped_rows`。
