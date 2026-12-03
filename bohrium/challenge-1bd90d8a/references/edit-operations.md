# 图形编辑操作与未编辑部件不变式

编辑任务必须提供 base spec、edited spec 和显式操作清单；不支持的操作或歧义目标直接拒绝。

```json
{
  "version": 1,
  "operations": [
    {"op": "replace", "target_id": "node-1"},
    {"op": "replace", "path": "/nodes/0/label"},
    {"op": "add", "target_id": "node-2", "path": "/nodes/1"},
    {"op": "remove", "target_id": "old-node"}
  ]
}
```

支持 replace/update/set、add、remove/delete；路径采用 RFC 6901 JSON Pointer。同时给出 ID 和路径时，
二者必须指向同一项目或其内部位置。裸 ID 有歧义时必须用精确路径消歧。

```bash
python3 /skills/weekly-skill/scripts/edit_check.py \
  --base /input/base_spec.json --edited /app/work/edited_spec.json \
  --ops /input/edit_ops.json --report /app/output/edit_report.json \
  --base-svg /input/base.svg --edited-svg /app/output/figure_editable.svg
```

base/edited SVG 可选但必须成对提供。检查器对每个未编辑对象计算规范化 SHA-256，覆盖文本、几何、
样式、source_id、来源、数据引用及未知字段；顶层未声明部分也必须一致。提供 SVG 时进一步逐 XML 元素
比较标签、属性、文本、子元素及顺序。未声明修改、增删、图元变化或来源变化均 exit 2。

edit_report.json 是可选报告族：存在时 result.json.checks.edit 必须与其 valid/errors 摘要一致；
edit_report.valid=false 或存在交付错误时禁止 completed。纯生成任务无需该报告。
