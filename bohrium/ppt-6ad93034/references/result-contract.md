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
  "delivery_version": "v2（编辑任务指明交付版本）",
  "files": {
    "editable_source": ["deck.v2.pptx"],
    "exports": ["deck.v2.pdf"],
    "previews": ["deck.v2_preview-01.png ... deck.v2_preview-N.png"],
    "records": ["provenance.json", "ledger_report.json", "build_report.json",
                "deck_report.json", "changes.v1-v2.json", "diff_v1_v2.json"]
  },
  "versions": [{"version": "v1", "slides": 6, "changes": null},
                {"version": "v2", "slides": 5, "changes": "changes.v1-v2.json"}],
  "sources": [{"file": "paper.pdf", "pages_used": [1, 2, 3, 4, 5],
                "figures_used": [{"figure": "Figure 2", "page": 4, "as": "fig2_p4.png", "mode": "referenced"}]}],
  "uncertainty": [{"topic": "Fig.3 为位图无法取数", "handling": "只引用原图，未重绘"}],
  "checks": {
    "ledger": {"valid": true, "n_errors": 0, "n_warnings": 0},
    "edit": {"ops_applied": 2, "numbers_lost": 0, "numbers_new": 0, "terms_lost": 0},
    "deck": {"status": "ok_with_warnings", "slides": 5, "previews": 5}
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
| `completed` | 台账校验通过；PPTX 结构校验通过；PDF + 逐页预览齐备；证据映射与版本记录完整 |
| `partial` | 任一环节未完成（如图表无法提取、渲染器缺失、编辑不变式有未决警告）；`limits` 逐项说明 |
| `failed` | 论文不可读或无法建立主线；仍写 result.json 说明失败点 |

## 诚实性要求

- `checks` 来自脚本真实输出；预览由 deck 真实渲染；不手写伪造成绩。
- 提取失败、占位符降级、字体替换、页数取舍、编辑中丢弃的数字、重绘拒绝理由分别记录。
