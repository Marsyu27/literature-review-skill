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
             "route": "straight|elbow", "source_id": "R1"},
            {"from": "branchA", "to": "branchB", "kind": "parallel",
             "route": "none|double", "source_id": "R7"}],
  "legend": {"x": 500, "y": 20, "title": "Legend",
             "items": [{"kind": "activate", "label": "activation"},
                        {"kind": "inhibit", "label": "inhibition"},
                        {"kind": "node", "fill": "#dceefb", "stroke": "#2f6f9f", "label": "kinase"}]}
}
```

- 形状：`box | round | ellipse | diamond | cylinder`；边 `kind` 同受控词表
  （机器可读词表：`references/relation-kinds.json`，两脚本启动时加载）。
- `parallel` 的 `route`：`none`（默认，同层并列无连线，需节点同层对齐）或
  `double`（双实线连接）；其余边的 `route` 为 `straight`（默认）或 `elbow`。

## 语义一致性（v1.2 起强制，--spec 交叉校验）

图稿规格与台账不仅要"引用得上"，还必须"内容一致"：

1. **边的 kind 一致**：spec 边带 `source_id: "R#"` 时，`spec_edge.kind` 必须等于
   台账该关系的 `kind`（禁止把 activate 画成 inhibit）。
2. **端点实体一致**：通过端点节点的 `source_id` 映射回实体，spec 边的两个端点
   必须与台账关系的 from/to 相同。activate/inhibit/translocate/indirect/flow 有方向；
   `bind`、`parallel` 允许端点互换。
3. **节点标签对应实体**：节点 `source_id` 必须指向实体（不能指向关系或数据条目），
   节点 `label` 必须等于该实体 `name` 或其别名。别名两处可登记：
   实体条目内 `"aliases": ["..."]`，或台账顶层 `"aliases": {"E2": ["ExampleReceptor"]}`。
   匹配忽略大小写与空白（含换行）。
4. **数值一致**：节点 `label`/`sublabel` 中出现的数值必须能在台账 `data[]`
   的 `value` 或 `condition` 中找到（单个数字及黏连字母的编号如 pY1068 不视为数据）。
   确需出现非数据数字（如步骤号）时，该节点设 `"numeric_exempt": true` 并在
   changes.json 中写明依据。

任一违反即为 error（exit 2），不得带错导出；端点实体无法核实（节点缺 source_id）给警告。

## 几何版面 QA（v1.3 起，每次构建自动执行）

`build_svg` 内的 `layout_qa()` 把下列问题全部写入 warnings（`--warnings-out` 可存 JSON）：

| 检查 | 内容 | 建议输出 |
|-|-|-|
| 节点越界 | 节点包围盒超出画布 | clamp 建议坐标（四边留 12 px 边距） |
| 节点重叠 | 任意两节点包围盒相交 | 警告（原检查并入本函数） |
| 泳道越界 | lane 矩形超出画布 | 警告 |
| 图例越界 | 按真实图例几何估算越出画布 | clamp 建议 x/y |
| 泳道/分组不一致 | 节点 `group` 指向的 lane 未包含节点中心 | 警告（移入泳道或改 group） |
| 边穿过无关节点 | 直线/elbow/双实线折线与端点之外的节点相交 | 警告并建议 `avoid_nodes` |
| 边标签碰撞 | 标签估算框压到节点，或两个边标签互相重叠 | 警告并建议 `avoid_nodes` 偏移 |

## 可选自动布局与 QA 自动修复（v1.6）

只给泳道与关系、不写坐标时，启用粗排：

```json
{"layout": {"mode": "auto", "cell_w": 200, "cell_h": 96, "node_w": 130, "node_h": 54}}
```

或 CLI 加 `--auto-layout`。规则：方向性关系（activate/inhibit/translocate/indirect/flow/bind）
按拓扑从源到汇分层；`parallel` 的端点用并查集合为同一层；`contains` 由泳道嵌套表达；
每条泳道占一行，层为列，同层多个节点纵向堆叠；画布/泳道尺寸按需要自动扩展。
成环时分量放到下一层并给出 `auto_layout: cycle` 警告。自动布局只负责粗排，
Agent 仍需做局部调整并复核预览。

`--auto-fix` 让 layout_qa 直接应用安全修复并记录 `auto-fix` 警告：节点/图例 clamp 入画布、
节点中心移入所声明泳道、穿越或标签碰撞的边自动启用 `avoid_nodes`。节点重叠不自动移动，
仍需人工调整。

标签断行：先按空格/词断行（拉丁）；仍超宽的 token 或 CJK 文本按字符硬断。
节点标签溢出警告同时给出建议 `w`/`h`，不再只报"可能溢出"。

## 图例、颜色与图注一致性（v1.6.1）

- `layout_qa()` 比对图例与图面：实际使用的 edge kind 缺图例条目 → `legend_missing`；
  图例存在未使用的 edge kind → `legend_redundant`；节点 `fill/stroke` 组合同样逐项比对，
  缺项与冗余均警告。图例中的 edge 条目可用 `stroke` 指定与图面一致的颜色。
- 箭头端头颜色跟随边色：构建器为每种实际 stroke 色生成 `mk-arrow-rrggbb` 等 marker 变体
  （#rgb 展开为 rrggbb，命名颜色使用净化后缀），不再统一灰色。
- `title` 的语义是**底部图注**（绘制于左下角，y=H-12），不是顶部标题；子图标签仍在左上。

### avoid_nodes（边级选项）

```json
{"from": "A", "to": "C", "kind": "activate", "label": "long label", "avoid_nodes": true}
```

- 原路线穿越节点时：枚举 straight、两种 elbow、上/下/左/右 detour 与 U 形路线，
  按"剩余穿越数（画布外路线另罚 10）→ 路径长度"评分选最优；仍无法完全避让时
  追加警告，提示人工调坐标。
- 标签碰撞时：把标签放在最长线段中点，再沿该线段法线按 8/12/16/22/30/40 px 双向偏移，
  取第一个不压节点的位置；最终仍碰撞才警告。
- QA 报告会区分"输入布局存在穿越（将自动处理）"与"自动处理后仍失败"。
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
