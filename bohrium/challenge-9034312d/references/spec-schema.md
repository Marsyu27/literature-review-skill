# 规格 schema 速查（apparatus_ledger / route_spec / provenance / changes）

## apparatus_ledger.json（阶段 1，事实闸门）

```json
{
  "case_id": "来自 /input/case.json",
  "parts": [
    {"id": "P2", "name": "ExampleReactor", "type": "reactor", "index": 1,
     "params": {"volume": "2 L", "temperature": "80 °C"},
     "source": {"file": "methods.pdf", "page": 2, "section": "Apparatus", "quote": "..."}}
  ],
  "ports": [
    {"id": "P2.in", "part": "P2", "name": "feed", "direction": "in", "medium": "material"},
    {"id": "P2.out", "part": "P2", "name": "effluent", "direction": "out", "medium": "material",
     "manifold": true}
  ],
  "connections": [
    {"id": "C1", "from_port": "P1.out", "to_port": "P2.in", "medium": "material",
     "role": "main", "label": "feed", "source": {"file": "...", "quote": "..."}}
  ],
  "steps": [
    {"id": "S1", "seq": 1, "kind": "action", "action": "Charge feed to tank", "parts": ["P1"],
     "source": {"file": "...", "quote": "..."}},
    {"id": "S4", "seq": 4, "kind": "loop-back", "action": "Recycle residue", "back_to": 2,
     "parts": ["P2"], "source": {"file": "...", "quote": "..."}}
  ],
  "stages": [
    {"id": "ST1", "seq": 1, "goal": "...", "methods": ["..."], "inputs": ["..."],
     "outputs": ["..."], "depends_on": [], "milestones": ["M1: ..."],
     "source": {"file": "...", "quote": "..."}}
  ],
  "constraints": [{"id": "C1", "kind": "export|layout", "detail": "..."}],
  "uncertainties": [{"id": "U1", "topic": "...", "detail": "...", "handling": "..."}]
}
```

- `medium` ∈ material/energy/information；`role` ∈ main/split/merge/recycle/waste/utility；
  `kind` ∈ action/parallel/loop-back/terminal；`direction` ∈ in/out/both。
- `source.file` 必填，`page/section/quote` 至少一项。校验：

```bash
python3 /skills/weekly-skill/scripts/apparatus_ledger.py validate \
  --ledger apparatus_ledger.json --spec route_spec.json --report ledger_report.json
```

## route_spec.json（阶段 2–3，route_build.py 输入）

```json
{
  "canvas": {"width": 760, "height": 460, "background": "#ffffff"},
  "panels": [{"label": "A", "x": 12, "y": 24}],
  "lanes": [{"id": "ST1", "label": "Stage 1 · 目标", "x": 30, "y": 60, "w": 220, "h": 340}],
  "nodes": [
    {"id": "R1", "shape": "cylinder", "label": "Reactor", "sublabel": "R-101",
     "step": 2, "x": 320, "y": 150, "w": 120, "h": 80, "fill": "#dceefb", "stroke": "#2f6f9f",
     "ports": [{"id": "in", "side": "W", "offset": 0.4, "name": "feed"},
                {"id": "out", "side": "E", "offset": 0.6, "name": "effluent"}],
     "source_id": "P2", "group": "ST1"}
  ],
  "edges": [
    {"from": "T1", "to": "R1", "from_port": "T1.out", "to_port": "R1.in",
     "medium": "material", "role": "main", "label": "feed", "source_id": "C1"},
    {"from": "S1", "to": "R1", "medium": "material", "role": "recycle",
     "route": "arc", "arc": 70, "label": "recycle", "source_id": "C5"}
  ],
  "legend": {"x": 560, "y": 24, "title": "Legend",
             "items": [{"medium": "material", "label": "material flow"},
                        {"medium": "energy", "label": "energy"},
                        {"medium": "information", "label": "control signal"},
                        {"kind": "step", "label": "step no. = text order"},
                        {"kind": "milestone", "label": "milestone"}]}
}
```

- 节点端口 `side` ∈ N/E/S/W，`offset` 0–1；边优先连接命名端口，默认直角走线。
- 步骤编号徽标 `step` 必须对应台账步骤 seq（校验器强制）。
- 形状：box/round/ellipse/diamond（判据/里程碑）/cylinder（罐/容器）。

## provenance.json / changes.json

- provenance：`{figure, elements: [{svg_id, source_id, locator}], exports, reports}`。
- changes（编辑任务必交）：`{base, edits: [{target, before, after, reason, source_locator, confirmed}]}`。
