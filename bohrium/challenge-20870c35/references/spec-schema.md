# 规格 schema 速查（talk_ledger / provenance / changes）

## talk_ledger.json（内容组织台账 = 校验器与构建器的输入）

```json
{
  "case_id": "来自 /input/case.json",
  "meta": {
    "title": "汇报标题", "subtitle": "作者/单位", "venue": "评审会",
    "minutes": 8, "date": "2026-11-30",
    "goal": {"statement": "让评委认可 ExampleCat 路线的有效性",
              "success_criteria": ["核心主张有 2 组证据页支撑", "能回答对照充分性质疑"]},
    "audience": {"type": "reviewers",
                  "prior_knowledge": "光催化领域专家",
                  "concerns": ["对照是否充分", "循环稳定性证据"]},
    "glossary_notes": "（mixed/public 听众必填）需当页解释的术语",
    "contribution": "一句话贡献声明（页序规划的依据）"
  },
  "slides": [
    {"seq": 1, "role": "title", "title": "汇报标题", "subtitle": "作者/单位",
     "notes": "开场 30 秒。"},
    {"seq": 4, "role": "results", "title": "ExampleCat 60 min 去除 92% 染料",
     "strength": "strong",
     "bullets": [{"text": "去除率 92%（60 min，对照 12%）", "level": 0,
                   "source": {"file": "paper.pdf", "page": 5, "quote": "removed 92 % within 60 min"}}],
     "figures": [{"file": "fig2_p4.png", "caption": "Fig. 2 | Removal vs time (%)",
                   "source": {"file": "paper.pdf", "page": 4, "figure": "Figure 2", "kind": "measurement"}}],
     "data_claims": [{"text": "92 %", "source": {"file": "paper.pdf", "page": 5, "quote": "removed 92 %"}}],
     "takeaway": "ExampleCat 显著优于对照",
     "notes": "过渡/强调/备答，不重复页面文字"},
    {"seq": 7, "role": "backup", "title": "补充：循环稳定性细节",
     "bullets": [{"text": "3 次循环保持 88%", "level": 0,
                   "source": {"file": "paper.pdf", "page": 5, "quote": "kept 88 %"}}],
     "data_claims": [{"text": "88 %", "source": {"file": "paper.pdf", "page": 5, "quote": "kept 88 %"}}],
     "notes": "仅在被追问循环稳定性时翻到此页。"}
  ],
  "qa": [
    {"id": "Q1", "category": "control",
     "question": "对照只有空白对照，是否充分？",
     "answer_points": [{"text": "对照组 60 min 仅 12%，见 paper.pdf p.4",
                          "source": {"file": "paper.pdf", "page": 4, "quote": "versus 12 %"}}],
     "backup_slide": 7}
  ],
  "uncertainties": [{"id": "U1", "topic": "...", "detail": "...", "handling": "..."}]
}
```

- `role` ∈ title/background/methods/results/discussion/conclusion/limitations/backup。
- `strength` ∈ strong/moderate/preliminary（主张页必填；校准规则见 talk-design.md）。
- `qa[].category` ∈ mechanism/data/control/limitation/other；四类核心须全覆盖。
- 要点/图/数据主张/回答要点均须页码来源；`backup_slide` 必须指向真实 backup 页。

## 命令

```bash
python3 /skills/weekly-skill/scripts/talk_ledger.py validate \
  --ledger talk_ledger.json --assets assets/ --report talk_ledger_report.json
python3 /skills/weekly-skill/scripts/pptx_build.py \
  --ledger talk_ledger.json --style styles/academic_light.json \
  --assets assets/ --out deck.pptx [--template template.pptx] --report build_report.json
python3 /skills/weekly-skill/scripts/deck_check.py \
  --pptx deck.pptx --ledger talk_ledger.json --out-prefix deck --report deck_report.json
```

## provenance.json / changes.json

- provenance：`{deck, slides: [{seq, role, claim, strength, evidence: [{bullet|figure|data, locator}]}], qa_refs, exports, reports}`
- changes：`{取舍记录: [{content, decision: on_slide|backup|dropped, reason}], 修改记录: [...]}`
