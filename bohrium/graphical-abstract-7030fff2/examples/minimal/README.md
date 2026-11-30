# 最小调用示例（合成示例，非正式案例）

> **声明**：本目录所有内容均为演示接口而编造的**合成示例**（材料名、数值、结论均为虚构），
> 仅用于说明输入、调用方式与产物形态，**不是**正式测试案例，也不代表任何正式案例结果。

## 示例场景

虚构研究（materials.mock.md）：光催化剂 ExampleCat 在模拟太阳光下 60 min 去除 92% 的
ExampleDye（对照 12%）。四联图形摘要：Question（染料废水难降解）→ Method（合成→光照→测试）
→ Result（迷你条形图，长度通道）→ Conclusion（降解为净水）。

## 完整命令序列

```bash
SKILL=/skills/weekly-skill          # 本地调试替换为本仓库根目录
W=/app/work; O=/app/output          # 本地调试替换为任意目录
EX=$SKILL/examples/minimal

# 阶段 1+4：storyline 台账校验（角色覆盖、要点来源、通道映射），并与图稿规格交叉核对
python3 $SKILL/scripts/ga_ledger.py validate \
  --ledger $EX/ga_ledger.example.json \
  --spec $EX/ga_spec.example.json --report $O/ledger_report.json

# 阶段 3：确定性生成单页 GA SVG（输出 spec 指纹用于复现性比对）
python3 $SKILL/scripts/ga_build.py \
  --spec $EX/ga_spec.example.json --layout $SKILL/layouts/flow_1x4.json \
  --out $O/ga_editable.svg --warnings-out $W/svg_warnings.json

# 阶段 5：导出合规 + 真实预览
python3 $SKILL/scripts/export_check.py \
  --svg $O/ga_editable.svg --out-prefix $O/ga \
  --formats pdf,png --dpi 300 --font Arial --report $O/export_report.json
pdftoppm -png -r 150 -singlefile $O/ga.pdf $O/preview_ga
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `ga_editable.svg` | 单页分层 SVG：四角色色带面板、阅读顺序徽标 1–4、面板间流向箭头、迷你条形图（含单位）、图例条带 |
| `ga.pdf/.png` | 由探测到的渲染器真实导出；export_report.json 记录检查项 |
| `preview_ga.png` | 由 ga.pdf 真实渲染的预览 |
| `ledger_report.json` | storyline/通道/溯源校验结果（本示例预期 valid=true） |
| 构建器输出 `fingerprint` | spec+layout 的 sha256，两次运行一致即复现性证据 |

## 异常自测（可选）

- 把 result 面板 seq 改成与 question 重复 → 台账校验报 panel seq 不连续唯一。
- 把 charts 的 data 改成 ["D9"] → 交叉校验报"数据未登记"（图中不允许无来源数字）。
- 给某面板放 4 条 on_figure 要点 → 校验警告超单页承载力。
- 两次运行 ga_build.py 比较 fingerprint，验证确定性复现。
