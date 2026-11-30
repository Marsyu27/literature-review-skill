# 最小调用示例（合成示例，非正式案例）

> **声明**：本目录所有内容均为演示接口而编造的**合成示例**（论文、数据、图、问答均为虚构），
> 仅用于说明输入、调用方式与产物形态，**不是**正式测试案例，也不代表任何正式案例结果。

## 示例场景

虚构论文 paper.mock.md（"页"用 section 扮演 PDF 页 1–5）→ **评审听众 8 分钟版**汇报：
- 可检查目标：让评委认可 ExampleCat 路线有效性（2 条成功判据）；
- 听众：reviewers（背景比例上限 25%——示例 5 张主叙事页中 1 张背景 = 25%，达标）；
- 5 张主叙事页 + 1 张 backup（对照与循环细节）；
- 主张页强度标注：结果页 strong（三次重复 + 测量图）、结论页 moderate（长周期稳定性未验证，U1）；
- qa[] 四类全覆盖：control（空白对照充分性）、mechanism（降解还是吸附）、data（92% 来源）、
  limitation（循环稳定性），回答要点页码可引用、指向真实备用页。

Figure 1 由 `make_example_figure.py` 现场生成（Skill 资源只收文本文件，不二进制发行图）。

## 完整命令序列

```bash
SKILL=/skills/weekly-skill          # 本地调试替换为本仓库根目录
W=/app/work; O=/app/output          # 本地调试替换为任意目录
EX=$SKILL/examples/minimal

# 阶段 0：生成示例图（正式案例中此步为 pdfimages/pdf-render-tool 从论文提取图表）
mkdir -p $W/assets
python3 $EX/make_example_figure.py --out $W/assets/fig1_p4.png

# 阶段 1：内容组织台账校验（目标/听众/叙事骨架/强度校准/问答闭环/页码证据）
python3 $SKILL/scripts/talk_ledger.py validate \
  --ledger $EX/talk_ledger.example.json --assets $W/assets \
  --report $O/talk_ledger_report.json

# 阶段 3：构建可编辑 PPTX（纯标准库；有模板时加 --template）
python3 $SKILL/scripts/pptx_build.py \
  --ledger $EX/talk_ledger.example.json \
  --style $SKILL/styles/academic_light.json \
  --assets $W/assets --out $O/deck.pptx --report $O/build_report.json

# 阶段 4：结构校验 + LibreOffice 真实渲染 PDF + 逐页 PNG 预览
python3 $SKILL/scripts/deck_check.py \
  --pptx $O/deck.pptx --ledger $EX/talk_ledger.example.json \
  --out-prefix $O/deck --report $O/deck_report.json
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `deck.pptx` | 6 页可编辑 deck（5 主叙事 + 1 灰色 backup）：角色色带、左文右图、页脚证据行、讲稿备注 |
| `deck.pdf` + `deck_preview-01..06.png` | LibreOffice 真实渲染的导出件与逐页预览 |
| `talk_ledger_report.json` | 组织层校验结果（目标/听众/骨架/强度/问答，本示例预期 valid=true） |

## 异常自测（可选）

- 把结果页 strength 改成 strong 并删掉全部 data_claims 与 figures → 校验报错（强度与证据不匹配）。
- 把 qa 的 limitation 条目删掉 → 校验警告（四类未全覆盖）。
- 把 backup_slide 改成 9（不存在）→ 校验报错（备用页不存在）。
- 加 3 张 background 页（评审听众背景比例超限）→ 校验警告（背景比例超 25%）。
- 把 methods 页挪到 results 之后 → 校验报错（叙事主骨架顺序错误）。
