# 规格 schema 速查（ga_ledger / ga_spec / provenance / changes）

## ga_ledger.json（阶段 1，事实闸门）

```json
{
  "case_id": "来自 /input/case.json",
  "storyline": [
    {"seq": 1, "role": "question",
     "key_points": [{"id": "K1", "text": "染料废水难降解", "on_figure": true,
       "source": {"file": "abstract.pdf", "page": 1, "quote": "..."}},
       {"id": "K2", "text": "传统方法成本高", "on_figure": false,
        "source": {"file": "...", "quote": "..."}}]},
    {"seq": 3, "role": "result", "key_points": [{"id": "K5", "text": "去除率 92%", "on_figure": true,
       "source": {"file": "...", "quote": "..."}}]}
  ],
  "entities": [{"id": "E1", "name": "ExampleCatalyst", "type": "material",
    "source": {"file": "...", "quote": "..."}}],
  "relations": [{"id": "R1", "from": "E1", "to": "E2", "kind": "flow",
    "source": {"file": "...", "quote": "..."}}],
  "data": [{"id": "D1", "subject": "E1", "value": 92, "unit": "%", "condition": "60 min",
    "source": {"file": "table.csv", "section": "col 'removal'"}}],
  "channels": [{"id": "CH1", "channel": "length", "data": ["D1"], "carrier": "mini bar chart",
    "source": {"file": "...", "quote": "..."}}],
  "captions": ["进图注的要点（on_figure=false）"],
  "uncertainties": [{"id": "U1", "topic": "...", "detail": "...", "handling": "..."}]
}
```

- `role` ∈ question/method/result/conclusion；`channel` ∈ color/length/area/brightness；
  `kind` ∈ activate/inhibit/bind/modify/translocate/recruit/indirect/flow/contains。

## ga_spec.json（阶段 2–3，ga_build.py 输入）

```json
{
  "title": "单页标题",
  "panels": [
    {"slot": "p1", "seq": 1, "role": "question", "header": "Question",
     "key_points": ["K1"], "key_point_texts": ["染料废水难降解"]},
    {"slot": "p3", "seq": 3, "role": "result", "header": "Result",
     "key_points": ["K5"], "key_point_texts": ["去除率 92%（60 min）"]}
  ],
  "nodes": [{"id": "cat", "shape": "round", "label": "ExampleCatalyst",
    "x": 300, "y": 200, "w": 150, "h": 56, "fill": "#dceefb", "stroke": "#2f6f9f", "source_id": "E1"}],
  "edges": [{"from": "cat", "to": "dye", "kind": "flow", "label": "degrades", "source_id": "R1"}],
  "charts": [{"id": "ch1", "x": 660, "y": 240, "w": 220, "h": 200, "unit": "%",
    "title": "Removal", "data": ["D1"],
    "items": [{"label": "control", "value": 12, "color": "#4C78A8"},
               {"label": "treated", "value": 92, "color": "#F58518"}]}],
  "color_scales": [{"x": 940, "y": 600, "label": "Expression (TPM)",
    "colors": ["#f7fbff", "#08306b"], "domain": [0, 600], "source_id": "D2"}],
  "legend": {"x": 40, "y": 640, "items": [{"kind": "flow", "label": "process"},
    {"fill": "#dceefb", "stroke": "#2f6f9f", "label": "catalyst"}]},
  "caption": "图注首句（其余进 provenance/captions）"
}
```

- 面板槽位来自 layouts/ 模板；`charts[].items` 的 value 必须与台账 data 值一致
  （`charts[].data` 登记引用的台账数据 id，交叉校验强制）。
- `key_points` 放要点 id 供交叉校验，`key_point_texts` 放实际渲染的短句。

## provenance.json / changes.json

- provenance：`{figure, panels: [{slot, role, key_points→locator}], elements: [{svg_id, source_id, locator}], exports, fingerprint, reports}`。
- changes（编辑任务必交）：`{base, edits: [{target, before, after, reason, source_locator, confirmed}]}`。
