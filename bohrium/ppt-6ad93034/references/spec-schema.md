# 规格 schema 速查（ppt_ledger / edit_ops / provenance / changes）

## ppt_ledger.vN.json（页级台账 = 构建器的唯一输入；每轮编辑一个版本）

```json
{
  "case_id": "来自 /input/case.json",
  "meta": {"title": "汇报标题", "subtitle": "作者/单位", "venue": "会议/组会",
            "audience": "受众（换受众编辑时更新）", "minutes": 12, "date": "2026-11-30",
            "contribution": "一句话贡献声明（页序规划的依据）"},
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
     "notes": "过渡/强调/备答三段式，不重复页面文字"}
  ],
  "uncertainties": [{"id": "U1", "topic": "...", "detail": "...", "handling": "..."}],
  "version_history": ["v2: 8 分钟评审版（见 changes.v1-v2.json）"]
}
```

- `role` ∈ title/background/methods/results/discussion/conclusion/limitations/backup。
- 要点 `source.page` 必填；图 `source.page + figure` 必填，`kind` ∈ measurement/schematic/photo/equation。
- `notes` 每页必填且不与页面文字重复。

## 生成与渲染命令

```bash
python3 /skills/weekly-skill/scripts/ppt_ledger.py validate \
  --ledger ppt_ledger.v1.json --assets assets/ --report ledger_report.json
python3 /skills/weekly-skill/scripts/pptx_build.py \
  --ledger ppt_ledger.v1.json --style styles/academic_light.json \
  --assets assets/ --out deck.v1.pptx [--template template.pptx] --report build_report.json
python3 /skills/weekly-skill/scripts/deck_check.py \
  --pptx deck.v1.pptx --ledger ppt_ledger.v1.json --out-prefix deck.v1 --report deck_report.json
```

## 编辑与迭代命令

```bash
python3 /skills/weekly-skill/scripts/deck_edit.py apply \
  --edits edit_ops.json --assets assets/ --skill-dir /skills/weekly-skill
python3 /skills/weekly-skill/scripts/deck_edit.py diff \
  --a ppt_ledger.v1.json --b ppt_ledger.v2.json --report diff_v1_v2.json
```

edit_ops.json 的字段与四类操作（move/drop/merge/rewrite）、编辑不变式
（数字不变式、术语一致性、结构再校验）见 references/edit-operations.md。

## provenance.json / changes.json

- provenance：`{deck, version, slides: [{seq, role, claim, evidence: [{bullet|figure|data, locator}]}], exports, reports}`
- changes（每轮一份）：`{base, out, ops: [{op, slide(s), reason, editor, numbers_lost, numbers_new, terms_lost}], edit_warnings, revalidation}`
