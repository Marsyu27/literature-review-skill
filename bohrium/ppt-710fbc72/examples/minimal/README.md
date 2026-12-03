# 最小调用示例（合成示例，非正式案例）

> 本目录论文、模板、数据和图均为接口演示用合成材料，不是正式案例或真实研究结果。

## 安全模板子集正向示例

`make_example_template.py` 现场生成单母版、单主题、标准 16:9 的合成模板；
`make_example_figure.py` 生成示例图。以下链路展示真实版式/主题继承，不做占位符级填充。

```bash
SKILL=/skills/weekly-skill
W=/app/work; O=/app/output
EX=$SKILL/examples/minimal
mkdir -p $W/assets $O

python3 $EX/make_example_template.py --skill-dir $SKILL --work $W --out $W/template.example.pptx
python3 $EX/make_example_figure.py --out $W/assets/fig1_p4.png

python3 $SKILL/scripts/tpl_inspect.py \
  --template $W/template.example.pptx --report $O/template_map.json
python3 $SKILL/scripts/ppt_ledger.py validate \
  --ledger $EX/ppt_ledger.example.json --assets $W/assets --report $O/ledger_report.json

python3 $SKILL/scripts/pptx_build.py \
  --ledger $EX/ppt_ledger.example.json --style $SKILL/styles/academic_light.json \
  --assets $W/assets --out $O/deck.pptx \
  --template $W/template.example.pptx --strict-layout --report $O/build_report.json

python3 $SKILL/scripts/tpl_inspect.py \
  --deck $O/deck.pptx --template $W/template.example.pptx --report $O/deck_map.json
python3 $SKILL/scripts/tpl_check.py \
  --pptx $O/deck.pptx --style $SKILL/styles/academic_light.json \
  --template $W/template.example.pptx --report $O/tpl_report.json --strict-layout
python3 $SKILL/scripts/deck_check.py \
  --pptx $O/deck.pptx --ledger $EX/ppt_ledger.example.json \
  --out-prefix $O/deck --report $O/deck_report.json --strict-layout
```

预期 `mode=template-safe-subset`、`inheritance_verified=true`，PPTX/PDF/PNG 页数一致。
继承验证只证明版式引用来自模板，不表示占位符级填充。

## 失败关闭示例

将模板改成多母版、多主题、4:3、无安全版式、断链、含宏或外部依赖后，构建应返回具体
unsupported_*、exit 2，不生成 PPTX；result.status 只能为 partial/failed，limits 写明原因。

## 无模板 scratch

省略 `--template` 即走 scratch 构建；同样执行严格布局、确定性指纹和真实渲染检查。
