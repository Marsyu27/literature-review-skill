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
  "template": {
    "file": "模板文件名",
    "layouts_seen": 7,
    "layout_used": "slideLayout1.xml (Blank)",
    "inheritance_verified": true,
    "theme_adaptation": {"colors_mapped": {"results": "8A2D3B"}, "ea_font": "模板中文字体"}
  },
  "files": {
    "editable_source": ["deck.pptx"],
    "exports": ["deck.pdf"],
    "previews": ["deck_preview-01.png ... deck_preview-N.png"],
    "records": ["template_map.json", "ledger_report.json", "build_report.json",
                "tpl_report.json", "deck_report.json", "provenance.json", "changes.json"]
  },
  "sources": [{"file": "paper.pdf", "pages_used": [1, 2, 3, 4, 5],
                "figures_used": [{"figure": "Figure 2", "page": 4, "as": "fig2_p4.png"}]}],
  "uncertainty": [{"topic": "模板无两图并排版式", "handling": "文本框排布并记录降级"}],
  "checks": {
    "ledger": {"valid": true, "n_errors": 0, "n_warnings": 0},
    "template": {"status": "ok", "inheritance": true, "off_theme_colors": 0,
                  "aspect_violations": 0, "off_ladder_sizes": 0},
    "deck": {"status": "ok_with_warnings", "slides": 6, "previews": 6}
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
| `completed` | 台账校验通过；**继承验证通过**；tpl_check 无 fail；PDF + 逐页预览齐备 |
| `partial` | 任一环节未完成（如占位符缺失降级、渲染器缺失、主题读取失败）；`limits` 逐项说明 |
| `failed` | 模板或论文不可读；仍写 result.json 说明失败点 |

## 诚实性要求

- `checks` 来自脚本真实输出；继承关系以 tpl_inspect 记录为准；不手写伪造成绩。
- 占位符降级、主题读取失败、字体替换、裁切依据、导出异常分别记录。
