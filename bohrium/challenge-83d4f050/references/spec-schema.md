# 规格 schema 速查（pathway_ledger / pathway_spec / provenance / changes）

## pathway_ledger.json（阶段 1，事实闸门）

```json
{
  "case_id": "来自 /input/case.json",
  "organism": "human | mouse | other",
  "entities": [
    {"id": "E1", "name": "EGFR", "entity_class": "protein",
     "compartment": "membrane", "aliases": ["HER1"], "external_id": "UniProt P00533（如材料给出）",
     "source": {"file": "paper.pdf", "page": 3, "section": "Results", "quote": "EGFR ..."}}
  ],
  "relations": [
    {"id": "R1", "from": "E1", "to": "E2", "kind": "modify", "mod": "P",
     "evidence": "strong", "source": {"file": "...", "page": 3, "quote": "..."}}
  ],
  "data": [
    {"id": "D1", "subject": "E2", "value": 512, "unit": "TPM", "condition": "treated",
     "source": {"file": "table.csv", "section": "col 'expr'"}}
  ],
  "constraints": [{"id": "C1", "kind": "export|layout|legend|edit-scope", "detail": "..."}],
  "uncertainties": [{"id": "U1", "topic": "...", "detail": "...", "handling": "..."}]
}
```

- `entity_class` ∈ gene/protein/complex/metabolite/rna/cell/compartment/process。
- `kind` ∈ activate/inhibit/bind/modify/translocate/recruit/indirect/flow/contains；
  `evidence` ∈ strong/putative/uncertain；`mod` ∈ P/Ub/Ac/Me/G/?。
- `source.file` 必填，`page/section/quote` 至少一项。校验：

```bash
python3 /skills/weekly-skill/scripts/pathway_ledger.py validate \
  --ledger pathway_ledger.json --spec pathway_spec.json --report ledger_report.json
```

## pathway_spec.json（阶段 2–3，pathway_build.py 输入）

```json
{
  "canvas": {"width": 720, "height": 560, "background": "#ffffff"},
  "panels": [{"label": "A", "x": 12, "y": 24}],
  "lanes": [
    {"id": "extracellular", "label": "Extracellular", "x": 30, "y": 50, "w": 660, "h": 90},
    {"id": "membrane", "label": "", "style": "membrane", "x": 30, "y": 140, "w": 660, "h": 26},
    {"id": "cytosol", "label": "Cytosol", "x": 30, "y": 166, "w": 660, "h": 230},
    {"id": "nucleus", "label": "Nucleus", "x": 30, "y": 396, "w": 660, "h": 140, "dash": true}
  ],
  "nodes": [
    {"id": "egfr", "entity_class": "protein", "shape": "box", "label": "EGFR",
     "x": 300, "y": 128, "w": 120, "h": 54, "transmembrane": true,
     "fill": "#dceefb", "stroke": "#2f6f9f", "source_id": "E1", "group": "membrane"}
  ],
  "edges": [
    {"from": "lig", "to": "egfr", "kind": "bind", "evidence": "strong", "source_id": "R1"},
    {"from": "inh", "to": "egfr", "kind": "inhibit", "evidence": "uncertain",
     "route": "arc", "arc": 70, "label": "feedback", "source_id": "R5"}
  ],
  "encoding": {
    "fill_scale": {"label": "Expression (TPM)", "colors": ["#f7fbff", "#08306b"],
                   "domain": [0, 600], "source_id": "D1"},
    "border_scale": {"label": "-log10(p)", "range": [1.0, 4.0], "source_id": "D2"}
  },
  "legend": {"x": 540, "y": 60, "title": "Legend",
             "items": [{"kind": "activate", "label": "activation"},
                        {"kind": "modify", "mod": "P", "label": "phosphorylation"},
                        {"kind": "inhibit", "evidence": "uncertain", "label": "inhibition (uncertain)"}]}
}
```

- 形状：box/round/ellipse/diamond/cylinder；基因实体 `entity_class: "gene"` 自动斜体。
- `transmembrane: true` 的节点必须骑跨 membrane 泳道（校验器检查）。
- 反馈/回边用 `route: "arc"` + `arc` 曲率；直角走线用 `route: "elbow"`。

## provenance.json / changes.json

- provenance：`{figure, elements: [{svg_id, source_id, locator}], encodings, exports, reports}`。
- changes（编辑任务必交）：`{base, edits: [{target, before, after, reason, source_locator, confirmed}]}`。
