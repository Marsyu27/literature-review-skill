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

### `checks` 字段必须与校验器逐一对应

`result_check.py` 按 `references/result-check-config.json` 的报告族，将 `checks.<name>` 与
**真实报告文件**逐字段比对，缺字段或值不符即 exit 2 阻断交付。本题两族都必填：

| `checks.<name>` | 必填键 | 来源 |
|-|-|-|
| `annotation` | `status`, `n_errors`, `n_warnings` | `annotation_report.json` 的 `status` 与 `checks[]` 中 fail/warn 计数 |
| `export` | `status`, `n_errors`, `n_warnings`, `renderer` | `export_report.json` 的 `status`、`checks[]` 计数、`export.renderer` |

注意：`renderer` 在 `export_report.json` 里位于嵌套的 `export` 对象（`e["export"]["renderer"]`），
不是顶层；`n_errors/n_warnings` 需按 `checks[]` 里 `status=="fail"`/`"warn"` 计数，不是 `n_fail/n_warn`。
照上表取值填入即可通过；**不要臆造字段名**。`status` 只能是报告真实值（`ok`/`ok_with_warnings` 等），
否则 completed 会被判为与报告矛盾而阻断。

## 状态判定

| status | 条件 |
|-|-|
| `completed` | 标注校验无 fail；可编辑源文件 + 全部要求格式导出 + 预览 + 行级映射齐备 |
| `partial` | 任一环节未完成但已交付可核验部分结果；`limits` 逐项说明 |
| `failed` | 源数据不可用或无法建立字段映射；仍写 result.json 说明失败点 |

## 诚实性要求

- `checks` 内容来自脚本真实输出文件，不手写伪造成绩；预览由导出件真实渲染。
- 数据缺列、空值跳过行、量级处置、字体替换、显著性取舍分别记录，不混为一谈。
