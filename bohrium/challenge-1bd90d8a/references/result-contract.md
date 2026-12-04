# result.json 契约（阶段 7 依据）

## 两条硬规则

1. `/app/output/result.json` 必须含 `case_id`（原样取自 `/input/case.json`）。
2. 案例 `output_contract` 列出的**全部字段原样出现**（字段名、层级不改）；下述模板用于填充内容。

## 建议结构

```json
{
  "case_id": "原样复制",
  "status": "completed | partial | failed",
  "limits": "partial/failed 必填：缺什么、为什么、影响哪些交付",
  "files": {
    "editable_source": ["figure.svg"],
    "exports": ["figure.pdf", "figure.png"],
    "previews": ["preview_figure.png"],
    "records": ["figure.mapping.json", "annotation_report.json", "export_report.json",
                "provenance.json", "changes.json"]
  },
  "sources": [
    {"file": "table1.csv", "version": "随案例文件名", "rows_used": "panel a: 1-24",
     "fields_used": ["dose", "response", "sem", "cell_line"]}
  ],
  "uncertainty": [
    {"topic": "误差列含义", "handling": "按材料措辞标注 SEM；材料未定义时在图注与本文同时说明"}
  ],
  "checks": {
    "annotation": {"status": "ok_with_warnings", "n_errors": 0, "n_warnings": 2},
    "export": {"status": "ok", "n_errors": 0, "n_warnings": 1, "renderer": "libreoffice"}
  }
}
```

### 三次交付调用

不要手工转录 `status/n_errors/n_warnings/renderer`。开始时只建立一次脚手架；主产物完成后统一登记；最后组装并终检：

```bash
python3 /skills/weekly-skill/scripts/workflow_checkpoint.py \
  --case /input/case.json --work-dir /app/work --output-dir /app/output \
  --stage minimal --report /app/work/checkpoint_minimal.json --limits "initial checkpoint"
# 主产物、报告和预览完成后
python3 /skills/weekly-skill/scripts/workflow_checkpoint.py \
  --case /input/case.json --work-dir /app/work --output-dir /app/output \
  --stage enhanced --report /app/work/checkpoint_registered.json
python3 /skills/weekly-skill/scripts/make_result.py \
  --case /input/case.json --output-dir /app/output --work-dir /app/work \
  --status completed --source table1.csv
```

`enhanced` 自动登记 `/app/output` 下实际产物；work 中额外交付文件在同一登记命令以 `--file` 补充。
最后一次调用自动继承登记的 result.json 与语义字段，从真实报告派生 checks，并运行一次独立 `result_check.py`，
无需再单独调用门禁；其他契约字段用 `--set FIELD=JSON` 填写。真实报告优先取 `/app/work` 的最终版本。

缺失摘要键或整个 `checks.<name>` 不构成阻断；声明值与真实报告矛盾、必需报告缺失或失败仍 exit 2。
证据不足时改用 `partial/failed` 并通过 `--limits` 写明缺口。

## 状态判定

| status | 条件 |
|-|-|
| `completed` | 标注校验无 fail；可编辑源文件 + 全部要求格式导出 + 预览 + 行级映射齐备 |
| `partial` | 任一环节未完成但已交付可核验部分结果；`limits` 逐项说明 |
| `failed` | 源数据不可用或无法建立字段映射；仍写 result.json 说明失败点 |

## 诚实性要求

- `checks` 内容来自脚本真实输出文件，不手写伪造成绩；预览由导出件真实渲染。
- 数据缺列、空值跳过行、量级处置、字体替换、显著性取舍分别记录，不混为一谈。
