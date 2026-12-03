# 最小调用示例（合成示例，非正式案例）

> **声明**：本目录所有内容均为演示接口而编造的**合成示例**（分子名、数值、机制均为虚构），
> 仅用于说明输入、调用方式与产物形态，**不是**正式测试案例，也不代表任何正式案例结果。

## 示例场景

虚构机制（materials.mock.md）：配体 ExampleLig 结合跨膜受体 EXAMPLER → 受体磷酸化激酶
ExampleK（修饰 P，strong）→ ExampleK 激活转录因子 ExampleT（证据 putative，长虚线）→
ExampleT 转运入核 → 激活 EXAMPLI 基因（斜体）→ 表达抑制蛋白 ExampleI →
ExampleI 反馈抑制 EXAMPLER（材料称"尚不清楚"，uncertain：点线+?，弧线绕行）。
节点填充色按虚构表达量（TPM）色阶编码，色阶图例自动生成。

## 完整命令序列

```bash
SKILL=/skills/weekly-skill          # 本地调试替换为本仓库根目录
W=/app/work; O=/app/output          # 本地调试替换为任意目录
EX=$SKILL/examples/minimal

# 阶段 2：从台账派生 spec（source_id/kind/端点/编码一致性由构造保证，无需手工对齐）
python3 $SKILL/scripts/pathway_scaffold.py \
  --ledger $EX/pathway_ledger.example.json \
  --out $W/pathway_spec.json --report $W/scaffold_report.json

# 阶段 1+4：台账校验（含命名规范与拓扑一致性），并与图稿规格交叉核对
python3 $SKILL/scripts/pathway_ledger.py validate \
  --ledger $EX/pathway_ledger.example.json \
  --spec $W/pathway_spec.json --report $O/ledger_report.json

# 阶段 3：生成可编辑分层 SVG（膜带、修饰徽标、证据线型、基因斜体、表达量色阶）
python3 $SKILL/scripts/pathway_build.py \
  --spec $W/pathway_spec.json \
  --out $O/pathway_editable.svg --warnings-out $W/svg_warnings.json

# 阶段 5：导出合规 + 真实预览
python3 $SKILL/scripts/export_check.py \
  --svg $O/pathway_editable.svg --out-prefix $O/pathway \
  --formats pdf,png --dpi 300 --font Arial --report $O/export_report.json
pdftoppm -png -r 150 -singlefile $O/pathway.pdf $O/preview_pathway
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `pathway_editable.svg` | 分层 SVG：layer-compartments（含膜带）/nodes/edges/legend；基因 EXAMPLI 斜体；kin 节点带 +P 徽标；R7 反馈边为点线弧线带 "?" |
| `pathway.pdf/.png` | 由探测到的渲染器真实导出；export_report.json 记录检查项 |
| `preview_pathway.png` | 由 pathway.pdf 真实渲染的预览 |
| `ledger_report.json` | 命名/拓扑/溯源校验结果（本示例预期 valid=true） |

## 异常自测（可选）

- 把 R3 的 kind 改成 "promote" → pathway_ledger.py 报未知 kind（受控词表）。
- 把 rec 节点的 transmembrane 删掉 → pathway_build.py warn：未骑跨膜带/组不一致。
- 把 E6 的别名改成与 E2 相同 → 台账校验报别名冲突。
- 把 encoding 的 source_id 改成 "D99" → 交叉校验报编码不可回溯。
