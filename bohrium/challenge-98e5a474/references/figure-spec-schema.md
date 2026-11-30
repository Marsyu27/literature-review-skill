# 图稿规格与台账 schema（速查）

## ledger.json（阶段 1 产物，事实闸门）

```json
{
  "case_id": "来自 /input/case.json",
  "entities": [
    {"id": "E1", "name": "实体名", "type": "protein|gene|metabolite|cell|step|...",
     "source": {"file": "paper.pdf", "page": 3, "section": "Results", "quote": "原文摘录"}}
  ],
  "relations": [
    {"id": "R1", "from": "E1", "to": "E2", "kind": "activate|inhibit|bind|translocate|indirect|contains|flow|parallel",
     "direction": "forward", "source": {"file": "...", "page": 0, "quote": "..."}}
  ],
  "data": [
    {"id": "D1", "subject": "E1", "value": 12.5, "unit": "nM", "condition": "24 h",
     "source": {"file": "table.csv", "section": "Table 2"}}
  ],
  "constraints": [
    {"id": "C1", "kind": "export|layout|legend|edit-scope", "detail": "单栏 85 mm，PDF+PNG 300 dpi"}
  ],
  "uncertainties": [
    {"id": "U1", "topic": "...", "detail": "...", "handling": "excluded|drawn-as-indirect|flagged-in-result"}
  ]
}
```

规则：`source.file` 必填；`page/section/quote` 至少一项；关系端点必须是已登记实体；
`kind` 只能取受控词表（见 entity-relation-grammar.md）。校验：

```bash
python3 /skills/weekly-skill/scripts/ledger.py validate \
  --ledger ledger.json --spec figure_spec.json --report ledger_report.json
```

## figure_spec.json（阶段 2–3 产物，svg_schematic.py 输入）

```json
{
  "canvas": {"width": 680, "height": 420, "background": "#ffffff"},
  "title": "可选图题",
  "panels": [{"label": "A", "x": 12, "y": 24}],
  "lanes": [{"id": "nucleus", "label": "Nucleus", "x": 380, "y": 60, "w": 260, "h": 300,
             "fill": "#f7f3ec", "stroke": "#b09a6a", "dash": true}],
  "nodes": [{"id": "egfr", "shape": "box", "label": "EGFR", "sublabel": "receptor",
             "x": 60, "y": 120, "w": 110, "h": 54, "fill": "#dceefb", "stroke": "#2f6f9f",
             "font_size": 13, "group": "membrane", "source_id": "E1"}],
  "edges": [{"from": "egfr", "to": "ras", "kind": "activate", "label": "pY1068",
             "route": "straight|elbow", "source_id": "R1"}],
  "legend": {"x": 500, "y": 20, "title": "Legend",
             "items": [{"kind": "activate", "label": "activation"},
                        {"kind": "inhibit", "label": "inhibition"},
                        {"kind": "node", "fill": "#dceefb", "stroke": "#2f6f9f", "label": "kinase"}]}
}
```

- 形状：`box | round | ellipse | diamond | cylinder`；边 `kind` 同受控词表。
- 每个节点/边必须带 `source_id` 回指台账（无来源的元素不得入图）。
- 坐标为 SVG px；85 mm 单栏 ≈ 321 px，178 mm 双栏 ≈ 673 px（96 dpi）。

## chart_spec.json（阶段 4 产物，chart_from_data.py 输入）

见 `scripts/chart_from_data.py` 文件头注释。要点：`chart` 取 `bar | grouped_bar | line | scatter`；
`series` 列决定图例；`colors` 若提供必须恰好覆盖全部数据系列；图例项、颜色数与数据分类数
由脚本强制一致，冲突即报错退出。

## provenance.json（阶段 6 产物）

```json
{"figure": "figure_editable.svg",
 "elements": [{"svg_id": "node-egfr", "source_id": "E1", "ledger": "ledger.json",
                "locator": {"file": "paper.pdf", "page": 3, "quote": "..."}}],
 "exports": ["figure.pdf", "figure.png"], "reports": ["export_report.json"]}
```

## changes.json（编辑任务必交）

```json
{"base": "原图文件名与版本", "edits": [{"target": "node-egfr", "before": "...", "after": "...",
  "reason": "依据 ledger R2：材料第 4 页将关系更正为 inhibit", "confirmed": "agent|user"}]}
```
