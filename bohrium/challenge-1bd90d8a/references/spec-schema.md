# 规格 schema 速查（data_map / chart_spec / mapping / provenance / changes）

## data_map.json（阶段 1，字段登记闸门）

```json
{
  "case_id": "来自 /input/case.json",
  "tables": [
    {"file": "table1.csv", "version": "随案例文件名", "rows": 24,
     "fields": [
       {"column": "dose", "role": "x", "unit": "nM", "used_in": "panel a"},
       {"column": "response", "role": "y", "unit": "%", "used_in": "panel a"},
       {"column": "sem", "role": "error", "meaning": "standard error of mean", "used_in": "panel a"},
       {"column": "cell_line", "role": "series", "used_in": "panel a"}
     ]}
  ],
  "sample_size": {"declared": "n = 3", "basis": "每组 3 行重复，来自 table1.csv"},
  "uncertainties": [
    {"topic": "sem 列含义", "detail": "材料未说明 SEM 还是 SD", "handling": "按材料措辞写 SEM 并在图注注明"}
  ]
}
```

## chart_spec.json（阶段 2–3，chart_build.py 输入）

```json
{
  "figure": {"style": "journal_double_column", "size": [7.0, 2.8], "dpi": 600,
             "font": "Arial", "title": "可选"},
  "panels": [
    {"label": "a", "chart": "grouped_bar", "data": "table1.csv",
     "x": "dose", "y": "response", "series": "cell_line", "error": "sem",
     "x_label": "Dose (nM)", "y_label": "Response (%)",
     "colors": {"A549": "#4C78A8", "H1299": "#F58518"},
     "log_y": false, "n_note": "n = 3",
     "significance": [{"x1": "0", "x2": "100", "stars": "**"}]},
    {"label": "b", "chart": "heatmap", "data": "table2.csv",
     "row": "gene", "col": "sample", "value": "log2fc",
     "diverging_center": 0, "cbar_label": "log2 fold change"}
  ]
}
```

- `chart`：`bar | grouped_bar | line | scatter | box | heatmap`。
- `colors` 若提供必须恰好覆盖全部系列，否则报错（图例-数据不一致是硬错误）。
- 单面板图：`panels` 只放一项，`label` 可省略。

## <stem>.mapping.json（阶段 3 产物，行级回溯）

```json
{"panels": [{"label": "a", "chart": "grouped_bar", "data_file": "/input/table1.csv",
   "series": [{"legend": "A549", "color": "#4C78A8", "x_col": "dose", "y_col": "response",
               "error_col": "sem", "data_rows": [1, 4, 7], "n_points": 3}],
   "skipped_rows": [12], "significance": [{"x1": "0", "x2": "100", "stars": "**"}]}],
 "exports": {"svg": "...", "pdf": "...", "png": "...", "dpi": 600, "font": "Arial"}}
```

行号为源表**数据行号（表头不计，从 1 开始）**；`skipped_rows` 是被跳过的空值行。

## provenance.json（阶段 6）

聚合 data_map 与 mapping：`{figure, panels: [{label, data_file, version, fields, series→rows}], exports, reports}`。

## changes.json（编辑任务必交）

`{base, edits: [{target, before, after, reason, source_locator, confirmed}]}` ——
编辑既有图时，before/after 引用图层/系列/标注，reason 引用来源定位。
