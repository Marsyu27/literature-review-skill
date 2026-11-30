# 编辑操作与迭代版本规范

## edit_ops.json（工作流 B 的输入）

```json
{
  "base_ledger": "ppt_ledger.v1.json",
  "out_ledger": "ppt_ledger.v2.json",
  "changes_out": "changes.v1-v2.json",
  "version_note": "8 分钟评审版：合并两页结果，要点面向评审改写",
  "glossary": ["ExampleCat", "sol-gel", "mg/L", "Xe lamp"],
  "ops": [
    {"op": "merge", "slides": [4, 5], "into_title": "60 min 去除 92%，且重复性稳定",
     "reason": "8 分钟版本压缩结果页", "editor": "agent"},
    {"op": "rewrite", "slide": 2, "reason": "换受众：导师→评审，强调缺口而非背景细节",
     "editor": "agent",
     "bullets": [{"text": "……", "level": 0, "source": {"file": "paper.pdf", "page": 2, "quote": "…"}}],
     "notes": "……"},
    {"op": "move", "slide": 3, "after": 2, "reason": "先方法后证据"},
    {"op": "drop", "slides": [6], "reason": "展望页超出页数上限，移入 backup"}
  ]
}
```

## 四类操作

| op | 语义 | 参数 |
|-|-|-|
| `move` | 调整页序 | slide, after |
| `drop` | 删除页（标题记入 changes，可回退） | slides[] |
| `merge` | 合并多页（要点/图/数据主张/备注并集，可改标题） | slides[], into_title |
| `rewrite` | 改写页内容（title/bullets/takeaway/notes/figures/data_claims 逐字段替换） | slide + 字段 |

- 压缩/扩写/换受众/换语言的**文字改写由 Agent 完成**，作为 rewrite 的内容；
  `deck_edit.py` 负责确定性应用、页序重排与不变式检查。
- 每轮编辑保存一个 ledger 版本（v1→v2→…）；**交付版在 result.json 指明**。

## 编辑不变式（apply 时强制检查）

1. **数字不变式**：rewrite 后该页原有数字（要点/takeaway/data_claims 中）不得丢失，
   除非整页 drop；出现**新数字**即警告——新数字必须在 data_claims 登记来源。
2. **术语一致性**：`glossary` 中术语（基因/方法/材料名、单位）在 base 页出现而 rewrite 后
   消失即警告——改写不得换术语。
3. **结构再校验**：编辑后的 ledger 自动重跑 ppt_ledger.py 全量校验（页码证据、备注重叠等），
   不通过则以退出码 2 拒绝。

## 版本管理与回退

- 每轮：新 ledger 版本 + changes.vN-vM.json（每个 op 的对象、理由、编辑人、检查结果）。
- `deck_edit.py diff --a v1 --b v2`：幻灯片级 diff（按标题配对：增/删页、要点数变化、
  备注是否变化），写入 diff 报告。
- **回退**：任意旧版 ledger 直接重跑构建与渲染即恢复该版 deck（同一 ledger 确定性产出
  同一版式）；"改坏了"时回到上一版重跑，再从 changes 记录选择性重做。
