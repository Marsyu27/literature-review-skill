# result.json 契约

## 两条硬规则

1. `/app/output/result.json` 必须含 `case_id`（原样取自 `/input/case.json`）。
2. 案例 `output_contract` 列出的**全部字段原样出现**；下述模板用于填充内容。

## 建议结构

```json
{
  "case_id": "原样复制",
  "status": "completed | partial | failed",
  "limits": "partial/failed 必填：缺什么、为什么、影响哪些交付",
  "talk_design": {
    "goal": "可检查目标陈述",
    "audience": "reviewers",
    "minutes": 8,
    "main_slides": 5,
    "backup_slides": 2,
    "qa_items": 4
  },
  "files": {
    "editable_source": ["deck.pptx"],
    "exports": ["deck.pdf"],
    "previews": ["deck_preview-01.png ... deck_preview-N.png"],
    "records": ["provenance.json", "talk_ledger_report.json", "build_report.json",
                "deck_report.json", "changes.json"]
  },
  "sources": [{"file": "paper.pdf", "pages_used": [1, 2, 3, 4, 5],
                "figures_used": [{"figure": "Figure 2", "page": 4, "as": "fig2_p4.png"}]}],
  "uncertainty": [{"topic": "Fig.3 分辨率不足", "handling": "整页裁剪并注明限制"}],
  "checks": {
    "talk_ledger": {"valid": true, "n_errors": 0, "n_warnings": 1},
    "deck": {"status": "ok_with_warnings", "slides": 7, "previews": 7}
  }
}
```

## 三次交付调用

开始时用 `workflow_checkpoint.py --stage minimal` 建立一次 partial 脚手架。主产物完成后统一登记，再组装并终检：

```bash
python3 /skills/weekly-skill/scripts/workflow_checkpoint.py \
  --case /input/case.json --work-dir /app/work --output-dir /app/output \
  --stage enhanced --report /app/work/checkpoint_registered.json
python3 /skills/weekly-skill/scripts/make_result.py \
  --case /input/case.json --output-dir /app/output --work-dir /app/work \
  --status completed --source paper.pdf
```

`enhanced` 自动登记 output 下实际产物；work 中额外交付文件在同一登记命令以 `--file` 补充。
最后一次调用自动继承登记内容与语义字段、派生 checks，并运行一次 `result_check.py`，无需再单独调用门禁。
其他契约字段用 `--set FIELD=JSON`。缺失摘要键不阻断；声明矛盾、必需报告缺失或失败仍 exit 2。
证据不足时改 `partial/failed` 并填写 `--limits`。

## 状态判定

| status | 条件 |
|-|-|
| `completed` | 台账校验通过（目标/听众/叙事/强度/问答闭环）；PPTX 结构校验通过；PDF + 逐页预览齐备；取舍记录完整 |
| `partial` | 任一环节未完成（如图表提取失败、渲染器缺失、问答证据不足）；`limits` 逐项说明 |
| `failed` | 材料不可读或无法建立主线；仍写 result.json 说明失败点 |

## 诚实性要求

- `checks` 来自脚本真实输出；预览由 deck 真实渲染；不手写伪造成绩。
- 目标/听众为推断时写明依据；取舍、降级、局限、问答证据缺口分别记录。
