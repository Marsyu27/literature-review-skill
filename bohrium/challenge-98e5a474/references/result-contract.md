# result.json 契约（阶段 7 依据）

## 两条硬规则

1. `/app/output/result.json` 必须包含 `case_id`（原样取自 `/input/case.json`）。
2. 案例 `output_contract` 中列出的**全部字段必须原样出现**（字段名、层级不改）；
   下列模板字段用于填充这些契约字段的内容，不替代契约本身。

## 建议结构

```json
{
  "case_id": "原样复制",
  "status": "completed | partial | failed",
  "limits": "partial/failed 时必填：缺什么、为什么、影响哪些交付",
  "files": {
    "editable_source": ["figure_editable.svg"],
    "exports": ["figure.pdf", "figure.png"],
    "previews": ["preview_figure.png"],
    "records": ["ledger.json 的副本 provenance.json", "changes.json", "export_report.json"]
  },
  "sources": [
    {"file": "paper.pdf", "pages_used": [2, 3, 4], "version": "随案例提供的文件名/版本"}
  ],
  "uncertainty": [
    {"topic": "材料未说明 X 的方向", "handling": "按 indirect 虚线绘制并在图注标注"}
  ],
  "checks": {
    "ledger": {"valid": true, "n_errors": 0, "n_warnings": 2},
    "export": {"status": "ok_with_warnings", "renderer": "rsvg-convert"}
  }
}
```

## 状态判定

| status | 条件 |
|-|-|
| `completed` | 台账校验通过；可编辑源文件 + 全部要求格式导出 + 预览 + 溯源记录齐备 |
| `partial` | 任一环节未能完成但已交付可核验的部分结果；`limits` 逐项说明 |
| `failed` | 无法从材料建立台账或无法生成任何图稿；仍须写 result.json 说明失败点 |

## 诚实性要求

- `checks` 的内容必须来自脚本真实输出（ledger_report.json / export_report.json），不手写伪造成绩。
- 预览图必须由导出件真实渲染而来。
- 材料缺失、无法判断、运行失败分别说明，不混为一谈。
