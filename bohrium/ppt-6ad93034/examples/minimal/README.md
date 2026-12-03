# 最小调用示例（合成示例，非正式案例）

> **声明**：本目录所有内容均为演示接口而编造的**合成示例**（论文、数据、图、编辑轮次均为虚构），
> 仅用于说明输入、调用方式与产物形态，**不是**正式测试案例，也不代表任何正式案例结果。

## 示例场景

虚构论文 paper.mock.md（"页"用 section 扮演 PDF 页 1–5）演示**生成 + 编辑迭代**完整链路：
v1 为 12 分钟组会版（6 页：标题/背景/方法/结果 A/结果 B/结论）；
一轮编辑得到 v2 为 8 分钟评审版（合并两页结果 + 背景页换受众改写，
数字 92/12/88/60 与术语 ExampleCat 等保持不变式）；
随后 diff 两版并演示回退。Figure 1 由 `make_example_figure.py` 现场生成
（Skill 资源只收文本文件，不二进制发行图）。

## 完整命令序列

```bash
SKILL=/skills/weekly-skill          # 本地调试替换为本仓库根目录
W=/app/work; O=/app/output          # 本地调试替换为任意目录
EX=$SKILL/examples/minimal

# 阶段 0：生成示例图（正式案例中此步为 pdfimages/pdf-render-tool 从论文提取图表）
mkdir -p $W/assets
python3 $EX/make_example_figure.py --out $W/assets/fig1_p4.png

# 工作流 A：v1 校验 → 构建 → 真实渲染预览
python3 $SKILL/scripts/ppt_ledger.py validate \
  --ledger $EX/ppt_ledger.v1.example.json --assets $W/assets --report $O/ledger_report.v1.json
python3 $SKILL/scripts/pptx_build.py \
  --ledger $EX/ppt_ledger.v1.example.json --style $SKILL/styles/academic_light.json \
  --assets $W/assets --out $O/deck.v1.pptx --report $O/build_report.v1.json
python3 $SKILL/scripts/deck_check.py \
  --pptx $O/deck.v1.pptx --ledger $EX/ppt_ledger.v1.example.json \
  --out-prefix $O/deck.v1 --report $O/deck_report.v1.json

# 工作流 B：应用编辑（数字/术语不变式 + 结构再校验）→ 重建 v2 → 渲染
cp $EX/ppt_ledger.v1.example.json $W/ && cp $EX/edit_ops.example.json $W/
python3 $SKILL/scripts/deck_edit.py apply \
  --edits $W/edit_ops.example.json --assets $W/assets --skill-dir $SKILL
python3 $SKILL/scripts/pptx_build.py \
  --ledger $W/ppt_ledger.v2.example.json --style $SKILL/styles/academic_light.json \
  --assets $W/assets --out $O/deck.v2.pptx --report $O/build_report.v2.json
python3 $SKILL/scripts/deck_check.py \
  --pptx $O/deck.v2.pptx --ledger $W/ppt_ledger.v2.example.json \
  --out-prefix $O/deck.v2 --report $O/deck_report.v2.json

# 逐轮 diff；回退 = 用旧版 ledger 重跑构建与渲染
python3 $SKILL/scripts/deck_edit.py diff \
  --a $W/ppt_ledger.v1.example.json --b $W/ppt_ledger.v2.example.json \
  --report $O/diff_v1_v2.json
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `deck.v1.pptx` / `deck.v2.pptx` | 两版可编辑 deck（v2 为合并结果页 + 换受众改写后的 5 页） |
| `deck.vN.pdf` + `deck.vN_preview-*.png` | LibreOffice 真实渲染的导出件与逐页预览 |
| `changes.v1-v2.example.json` | 本轮每个 op 的对象/理由/编辑人 + 数字与术语不变式检查结果 |
| `diff_v1_v2.json` | 两版幻灯片级 diff（增/删/改、要点数变化、备注是否变化） |

## 异常自测（可选）

- 在 rewrite 的新要点里引入未登记的新数字（如 "85%"）→ deck_edit 报错并以 2 退出。
- rewrite 删掉原文数字（如把 "92%" 改没）→ 报错并以 2 退出；显式 drop 整页是唯一例外的数字删除方式。
- rewrite 把术语 ExampleCat 改成别的名字 → glossary 校验报错并以 2 退出。
- drop 不存在的页码 → 报错退出；编辑后页序自动重排保持连续。
- 用 v1 ledger 重跑构建 → 得到与 deck.v1 完全一致的 deck（回退演示）。
