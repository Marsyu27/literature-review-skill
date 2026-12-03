# 最小调用示例（合成示例，非正式案例）

> **声明**：本目录所有内容均为演示接口而编造的**合成示例**（论文、数据、图均为虚构），
> 仅用于说明输入、调用方式与产物形态，**不是**正式测试案例，也不代表任何正式案例结果。

## 示例场景

虚构论文 paper.mock.md（"页"用 section 扮演 PDF 页 1–4）→ 10 分钟组会汇报，5 页 deck：
标题 / 背景（问题）/ 方法 / 结果（Fig. 1 + 92% vs 12%）/ 结论。
Figure 1 由 `make_example_figure.py` 现场生成（Skill 资源只收文本文件，不二进制发行图）。

## 完整命令序列

```bash
SKILL=/skills/weekly-skill          # 本地调试替换为本仓库根目录
W=/app/work; O=/app/output          # 本地调试替换为任意目录
EX=$SKILL/examples/minimal

# 阶段 0：生成示例图（正式案例中此步为 pdfimages/pdf-render-tool 从论文提取图表）
mkdir -p $W/assets
python3 $EX/make_example_figure.py --out $W/assets/fig1_p4.png

# 阶段 1：页级台账校验（页码证据、备注不重复、数字覆盖、页数与时长）
python3 $SKILL/scripts/ppt_ledger.py validate \
  --ledger $EX/ppt_ledger.example.json --assets $W/assets \
  --report $O/ledger_report.json

# 阶段 3：构建可编辑 PPTX（纯标准库；有模板时加 --template）
python3 $SKILL/scripts/pptx_build.py \
  --ledger $EX/ppt_ledger.example.json \
  --style $SKILL/styles/academic_light.json \
  --assets $W/assets --out $O/deck.pptx --report $O/build_report.json

# 阶段 4：结构校验 + LibreOffice 真实渲染 PDF + 逐页 PNG 预览
python3 $SKILL/scripts/deck_check.py \
  --pptx $O/deck.pptx --ledger $EX/ppt_ledger.example.json \
  --out-prefix $O/deck --report $O/deck_report.json
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `deck.pptx` | 5 页可编辑 deck：角色色带标题栏、左文右图（Fig. 1）、页脚证据行与页码、每页讲稿备注 |
| `deck.pdf` + `deck_preview-01..05.png` | LibreOffice 真实渲染的导出件与逐页预览 |
| `ledger_report.json` / `build_report.json` / `deck_report.json` | 校验、构建、渲染三份真实记录 |

## 异常自测（可选）

- 把某条要点的 `source.page` 删掉 → 校验报错（页级证据必填）。
- 把 notes 改成照抄 bullets → 校验警告（备注与页面文字重叠度过高）。
- 把 figures 的文件名改成不存在的 PNG → 校验报错（图表文件缺失）。
- 在标题、要点、takeaway 或图注里加入未登记数字（如 "85%"）→ 校验报错并退出 2；一位数百分比也不例外。
- 删除任一 data_claim 的 source.file/page/quote，或把 92% 改成 92 ppm → 校验报错并退出 2。
