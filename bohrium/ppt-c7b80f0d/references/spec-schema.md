# 规格 schema 速查（ppt_ledger / provenance / changes）

## ppt_ledger.json（阶段 1，主线骨架 + 页级证据映射 = 构建器的唯一输入）

```json
{
  "case_id": "来自 /input/case.json",
  "meta": {"title": "汇报标题", "subtitle": "作者/单位", "venue": "会议/组会",
            "audience": "受众", "minutes": 12, "date": "2026-11-30",
            "contribution": "一句话贡献声明（决定主线的依据）"},
  "slides": [
    {"seq": 1, "role": "title", "title": "汇报标题", "subtitle": "作者/单位",
     "notes": "开场 30 秒：一句话说明为什么讲这个工作。"},
    {"seq": 4, "role": "results", "title": "ExampleCat 60 min 去除 92% 染料",
     "bullets": [
       {"text": "去除率 92%（60 min，对照 12%）", "level": 0,
        "source": {"file": "paper.pdf", "page": 5, "quote": "removed 92 % within 60 min"}},
       {"text": "三次重复 SD < 3%", "level": 0,
        "source": {"file": "paper.pdf", "page": 5, "quote": "..."}}],
     "figures": [
       {"file": "fig2_p4.png", "caption": "Fig. 2 | Removal vs time (%)",
        "source": {"file": "paper.pdf", "page": 4, "figure": "Figure 2", "kind": "measurement"}}],
     "data_claims": [
       {"text": "92 %", "source": {"file": "paper.pdf", "page": 5, "quote": "removed 92 %"}},
       {"text": "12 %", "source": {"file": "paper.pdf", "page": 5, "quote": "12 % control"}}],
     "takeaway": "ExampleCat 显著优于对照（页主张的一句话）",
     "notes": "过渡：方法讲完自然落到效果。强调：92% 是 60 min 的去除率。备答：若被问重复性→p.5 三次重复 SD<3%。"}
  ],
  "uncertainties": [{"id": "U1", "topic": "...", "detail": "...", "handling": "..."}]
}
```

- `role` ∈ title/background/methods/results/discussion/conclusion/limitations/backup。
- 要点 `source.page` 必填；图 `source.page + figure` 必填；`source.kind` ∈ measurement/schematic。
- `notes` 每页必填，且不重复页面文字（校验器重叠度检查）。

## 校验与构建

```bash
python3 /skills/weekly-skill/scripts/ppt_ledger.py validate \
  --ledger ppt_ledger.json --assets assets/ --report ledger_report.json
python3 /skills/weekly-skill/scripts/pptx_build.py \
  --ledger ppt_ledger.json --style styles/academic_light.json \
  --assets assets/ --out deck.pptx [--template template.pptx] --report build_report.json
python3 /skills/weekly-skill/scripts/deck_check.py \
  --pptx deck.pptx --ledger ppt_ledger.json --out-prefix deck --report deck_report.json
```

## provenance.json（阶段 6，页级证据映射全表）

`{deck, slides: [{seq, role, claim, evidence: [{bullet|figure|data, locator}]}], exports, reports}`

## changes.json（编辑任务必交）

`{base, edits: [{slide, before, after, reason, source_locator, confirmed}]}`
