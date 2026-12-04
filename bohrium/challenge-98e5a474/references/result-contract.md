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
    "records": ["ledger.json 的副本 provenance.json", "changes.json",
                "spec_report.json", "export_report.json",
                "figure_editable.svg.fingerprint.json", "chart.fingerprint.json"]
  },
  "sources": [
    {"file": "paper.pdf", "pages_used": [2, 3, 4], "version": "随案例提供的文件名/版本"}
  ],
  "uncertainty": [
    {"topic": "材料未说明 X 的方向", "handling": "按 indirect 虚线绘制并在图注标注"}
  ],
  "checks": {
    "ledger": {"valid": true, "n_errors": 0, "n_warnings": 2},
    "spec": {
      "valid": true, "n_errors": 0, "n_warnings": 1,
      "vocabulary": "references/relation-kinds.json",
      "errors": [], "warnings": ["...原样摘录..."],
      "report_file": "spec_report.json"
    },
    "export": {"status": "ok_with_warnings", "renderer": "rsvg-convert",
                "n_errors": 0, "n_warnings": 1},
    "reproducible": {
      "figure": {
        "fingerprint": "构建器 stdout 与 .fingerprint.json 中的 sha256",
        "spec_sha256": "规范化 figure_spec.json 的 sha256",
        "builder_version": "1.5.0",
        "fingerprint_file": "figure_editable.svg.fingerprint.json"
      },
      "chart": {
        "fingerprint": "chart.mapping.json 的 fingerprint 同值",
        "spec_sha256": "规范化 chart_spec.json 的 sha256",
        "data_sha256": "CSV 原始字节的 sha256",
        "builder_version": "1.5.0",
        "fingerprint_file": "chart.fingerprint.json"
      }
    }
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
最后一次调用自动继承登记内容与语义字段、派生 checks 和 `checks.reproducible`，并运行一次 `result_check.py`，
无需再单独调用门禁。其他契约字段用 `--set FIELD=JSON`。缺失摘要键不阻断；声明矛盾、必需报告缺失或失败仍 exit 2。
证据不足时改 `partial/failed` 并填写 `--limits`。

## 状态判定

| status | 条件 |
|-|-|
| `completed` | 台账校验通过；**导出前最终 spec 交叉校验（spec_report.json）valid=true 且无 error**；可编辑源文件 + 全部要求格式导出 + 预览 + 溯源记录齐备；`checks.reproducible` 至少一个制品指纹且与指纹文件一致 |
| `partial` | 任一环节未能完成但已交付可核验的部分结果；`limits` 逐项说明 |
| `failed` | 无法从材料建立台账或无法生成任何图稿；仍须写 result.json 说明失败点 |

## 诚实性要求

- `checks` 的内容必须来自脚本真实输出（ledger_report.json / **spec_report.json** / export_report.json），不手写伪造成绩。
- `checks.spec` 对应**导出前最后一次** `ledger.py validate --spec` 的报告；若报告含 error，
  状态只能是 `partial`/`failed` 并在 `limits` 说明，不得标 `completed`。

## 交付门禁（v1.4）

最后一次 `make_result.py` 已自动运行以下门禁；只有使用 `--assemble-only` 或单独调试校验器时才需手工运行：

```bash
python3 /skills/weekly-skill/scripts/result_check.py \
  --case /input/case.json --result /app/output/result.json \
  --work-dir /app/work --report /app/output/result_check.json
```

- 支持 output_contract 的常见形态：字段名数组、`required` 列表、字段→说明的平铺映射、
  JSON-Schema 风格 `properties`；嵌套字段可用 `a.b` 点路径。
- `files` 下所有字符串均按交付文件处理：相对路径先在输出目录、再在工作目录查找；
  找不到即 error；仅存在于工作目录时警告需复制到 `/app/output`。
- 报告一致性以**工作目录中的最终报告**为准；输出目录副本与工作目录内容不同即 error，
  防止旧副本掩盖新失败。ledger/spec 核对 `valid/n_errors/n_warnings`，export 核对
  `status/renderer`（renderer 兼容顶层与 `export.renderer` 嵌套写法）。
- 退出码：0 可交付（允许警告）；2 契约违规，阻止交付；1 校验器自身运行失败。
- 通用化：九题共用同一份 `scripts/result_check.py`，各题 `references/result-check-config.json`
  声明自己的报告族、摘要类型、是否必需与可接受状态。output_contract 缺字段、错 case_id、文件不存在、
  实际报告失败却标 completed、partial/failed 无 limits 均非零退出；`checks` 缺摘要字段或条目不再阻断，
  由真实报告派生，但声明值矛盾仍阻断。
- 交付级布局策略：越界、缺字形、文本裁切、图例与图面不一致、元素重叠在构建报告中的
  `delivery_errors` 登记；result_check **始终**检查这些条目及旧版 warnings/checks，存在即禁止
  `completed`，不要求新增 result.json 字段。诚实 `partial/failed + limits` 可通过；
  普通美学建议保持 warning。
- `checks.reproducible`（v1.7）：`completed` 必须至少有一个制品指纹；每个条目需含
  `fingerprint` 与 `fingerprint_file`。指纹覆盖 spec/ledger、样式/布局、字体、源数据与图片
  原始字节、构建器版本和渲染器版本；SVG ID 仅用稳定 sha256，不用 Python hash()。
  导出报告以输入 SVG、实际渲染器/版本及导出参数形成交付指纹。result.json 可声明
  `spec_sha256`、`data_sha256`、`style_sha256`、`fonts_sha256`、`assets_sha256`、
  `template_sha256`、`builder_version` 等分项，门禁逐项与真实指纹文件比对。
- 预览图必须由导出件真实渲染而来。
- 材料缺失、无法判断、运行失败分别说明，不混为一谈。
