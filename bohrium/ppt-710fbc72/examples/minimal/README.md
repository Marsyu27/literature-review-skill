# 最小调用示例（合成示例，非正式案例）

> **声明**：本目录所有内容均为演示接口而编造的**合成示例**（论文、模板、数据、图均为虚构），
> 仅用于说明输入、调用方式与产物形态，**不是**正式测试案例，也不代表任何正式案例结果。

## 示例场景

虚构论文 paper.mock.md + **合成模板**（`make_example_template.py` 现场生成：酒红 accent 色板 +
Georgia/SimSun 字体的单页模板——Skill 资源只收文本文件，模板与图均不二进制发行）。
完整演示模板适配链路：模板清点 → 台账校验 → **主题自适应构建**（角色色带自动变为模板酒红色、
继承模板字体）→ 批量一致性/模板符合性核验 → 真实渲染预览。

## 完整命令序列

```bash
SKILL=/skills/weekly-skill          # 本地调试替换为本仓库根目录
W=/app/work; O=/app/output          # 本地调试替换为任意目录
EX=$SKILL/examples/minimal
mkdir -p $W/assets

# 阶段 0：现场生成合成模板与示例图（正式案例中模板由 /input 提供、图从论文提取）
python3 $EX/make_example_template.py --skill-dir $SKILL --work $W --out $W/template.example.pptx
python3 $EX/make_example_figure.py --out $W/assets/fig1_p4.png

# 阶段 1：模板清点（母版/版式/占位符/主题色板与字体，继承关系可查）
python3 $SKILL/scripts/tpl_inspect.py \
  --template $W/template.example.pptx --report $O/template_map.json

# 阶段 2：页级台账校验
python3 $SKILL/scripts/ppt_ledger.py validate \
  --ledger $EX/ppt_ledger.example.json --assets $W/assets --report $O/ledger_report.json

# 阶段 3：主题自适应构建（色带映射模板 accent 色、继承模板字体）
python3 $SKILL/scripts/pptx_build.py \
  --ledger $EX/ppt_ledger.example.json --style $SKILL/styles/academic_light.json \
  --assets $W/assets --out $O/deck.pptx \
  --template $W/template.example.pptx --report $O/build_report.json

# 阶段 4a：继承验证 + 批量一致性/模板符合性核验
python3 $SKILL/scripts/tpl_inspect.py \
  --deck $O/deck.pptx --template $W/template.example.pptx --report $O/deck_map.json
python3 $SKILL/scripts/tpl_check.py \
  --pptx $O/deck.pptx --style $SKILL/styles/academic_light.json \
  --template $W/template.example.pptx --report $O/tpl_report.json

# 阶段 4b：结构校验 + LibreOffice 真实渲染 PDF + 逐页 PNG 预览
python3 $SKILL/scripts/deck_check.py \
  --pptx $O/deck.pptx --ledger $EX/ppt_ledger.example.json \
  --out-prefix $O/deck --report $O/deck_report.json
```

## 预期产物（示意说明，非真实运行输出）

| 产物 | 说明 |
|-|-|
| `template_map.json` | 模板清点：版式/占位符/主题色板（accent1=8A2D3B 酒红）/主题字体 |
| `deck.pptx` | 5 页可编辑 deck：**色带已变为模板酒红色系**、页脚证据行、讲稿备注 |
| `build_report.json` | theme_adaptation 明细（哪些角色映射到哪些 accent 槽位、继承字体） |
| `deck_map.json` | 产物继承验证：每页引用的版式来自模板（inheritance_verified=true） |
| `tpl_report.json` | 版式继承/主题色符合/整册一致性/字号阶梯/图表纵横比核验结果 |
| `deck.pdf` + 逐页预览 | LibreOffice 真实渲染 |

## 异常自测（可选）

- 手工把某页色带改成模板外的绿色 → tpl_check 报 off-theme 颜色。
- 把嵌入图在台账外的位置拉伸（手工改 ext）→ tpl_check 报 figure_aspect_preserved fail。
- 在某页加 15pt 文字（阶梯外字号）→ tpl_check 报 off-ladder。
- 模板换成无主题部件的损坏包 → build_report 记录主题读取失败并以预设继续。
