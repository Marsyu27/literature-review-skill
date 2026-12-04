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
    "editable_source": ["route_editable.svg"],
    "exports": ["route.pdf", "route.png"],
    "previews": ["preview_route.png"],
    "records": ["apparatus_ledger.json 副本 provenance.json", "ledger_report.json",
                "changes.json", "export_report.json"]
  },
  "sources": [
    {"file": "methods.pdf", "pages_used": [2, 3], "version": "随案例提供的文件名/版本"}
  ],
  "uncertainty": [
    {"topic": "材料未说明 P-2 出口去向", "handling": "不画该连接；图中以 boundary 端口处理并登记"}
  ],
  "checks": {
    "ledger": {"valid": true, "n_errors": 0, "n_warnings": 2},
    "export": {"status": "ok_with_warnings", "renderer": "libreoffice"}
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
| `completed` | 台账校验通过；可编辑源文件 + 要求格式导出 + 预览 + 溯源齐备 |
| `partial` | 任一环节未完成但交付了可核验部分；`limits` 逐项说明 |
| `failed` | 无法从材料建立台账或无法成图；仍写 result.json 说明失败点 |

## 诚实性要求

- `checks` 来自脚本真实输出文件；预览由导出件真实渲染；不手写伪造成绩。
- 参数缺失、描述歧义、接口冲突、未画缺口、字体替换、导出失败分别记录。
