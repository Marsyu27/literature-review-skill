# 规格 schema 速查（ppt_ledger / template_map / 报告）

## ppt_ledger.json（页级台账 = 构建器输入）

```json
{
  "case_id": "来自 /input/case.json",
  "meta": {"title": "汇报标题", "subtitle": "作者/单位", "venue": "会议",
            "audience": "受众", "minutes": 12, "date": "2026-11-30",
            "contribution": "一句话贡献声明"},
  "slides": [
    {"seq": 1, "role": "title", "title": "汇报标题", "subtitle": "作者/单位",
     "notes": "开场 30 秒。"},
    {"seq": 4, "role": "results", "title": "ExampleCat 60 min 去除 92% 染料",
     "bullets": [{"text": "去除率 92%（60 min，对照 12%）", "level": 0,
                   "source": {"file": "paper.pdf", "page": 5, "quote": "removed 92 % within 60 min"}}],
     "figures": [{"file": "fig2_p4.png", "caption": "Fig. 2 | Removal vs time (%)",
                   "source": {"file": "paper.pdf", "page": 4, "figure": "Figure 2", "kind": "measurement"}}],
     "data_claims": [{"text": "92 %", "source": {"file": "paper.pdf", "page": 5, "quote": "removed 92 %"}}],
     "takeaway": "ExampleCat 显著优于对照",
     "notes": "过渡/强调/备答，不重复页面文字"}
  ],
  "uncertainties": [{"id": "U1", "topic": "...", "detail": "...", "handling": "..."}]
}
```

- `role` ∈ title/background/methods/results/discussion/conclusion/limitations/backup。
- 要点 `source.page` 必填；图 `source.page + figure` 必填；`notes` 每页必填且不照抄页面。

## template_map.json（tpl_inspect 产物，继承关系可查）

`{file, slide_size, masters[], layouts: [{part, name, type, placeholders: [{type, idx, x, y, w, h}]}],
themes: [{part, colors: {accent1..}, fonts: {majorFont, minorFont}}], slides: [{part, layout, has_notes, layout_from_template}], inheritance_verified}`

## 命令序列

```bash
python3 /skills/weekly-skill/scripts/tpl_inspect.py \
  --template template.pptx --report template_map.json
python3 /skills/weekly-skill/scripts/ppt_ledger.py validate \
  --ledger ppt_ledger.json --assets assets/ --report ledger_report.json
python3 /skills/weekly-skill/scripts/pptx_build.py \
  --ledger ppt_ledger.json --style styles/academic_light.json \
  --assets assets/ --out deck.pptx --template template.pptx --report build_report.json
python3 /skills/weekly-skill/scripts/tpl_check.py \
  --pptx deck.pptx --style styles/academic_light.json \
  --template template.pptx --report tpl_report.json
python3 /skills/weekly-skill/scripts/deck_check.py \
  --pptx deck.pptx --ledger ppt_ledger.json --out-prefix deck --report deck_report.json
```

## 四份报告分工

| 报告 | 内容 |
|-|-|
| ledger_report.json | 页级内容校验（证据/纪律/备注/数字） |
| build_report.json | 构建模式、**theme_adaptation 明细**、溢出估算警告 |
| tpl_report.json | 版式继承、主题色符合、整册一致性、字号阶梯、图表纵横比 |
| deck_report.json | 包结构、页数/备注覆盖、真实渲染 PDF/预览、字体可见性 |
