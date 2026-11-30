# result.json 契约（阶段 7 依据）

## 两条硬规则

1. `/app/output/result.json` 必须含 `case_id`（原样取自 `/input/case.json`）。
2. 案例 `output_contract` 列出的**全部字段原样出现**；下述模板用于填充内容。

## 建议结构

```json
{
  "case_id": "原样复制",
  "status": "completed | partial | failed",
  "limits": "partial/failed 必填：缺什么、为什么、影响哪些交付",
  "files": {
    "editable_source": ["pathway_editable.svg"],
    "exports": ["pathway.pdf", "pathway.png"],
    "previews": ["preview_pathway.png"],
    "records": ["pathway_ledger.json 副本 provenance.json", "ledger_report.json",
                "changes.json", "export_report.json"]
  },
  "sources": [
    {"file": "paper.pdf", "pages_used": [3, 4], "version": "随案例提供的文件名/版本"}
  ],
  "uncertainty": [
    {"topic": "材料未说明 R3 的方向", "handling": "按 indirect 点线绘制并标注 '?'"}
  ],
  "checks": {
    "ledger": {"valid": true, "n_errors": 0, "n_warnings": 3},
    "export": {"status": "ok_with_warnings", "renderer": "libreoffice"}
  }
}
```

## 状态判定

| status | 条件 |
|-|-|
| `completed` | 台账校验通过；可编辑源文件 + 要求格式导出 + 预览 + 溯源齐备 |
| `partial` | 任一环节未完成但交付了可核验部分；`limits` 逐项说明 |
| `failed` | 无法从材料建立台账或无法成图；仍写 result.json 说明失败点 |

## 诚实性要求

- `checks` 来自脚本真实输出文件，不手写伪造成绩；预览由导出件真实渲染。
- 材料缺失、方向不明、名称歧义、字体替换、导出失败分别记录，不混为一谈。
