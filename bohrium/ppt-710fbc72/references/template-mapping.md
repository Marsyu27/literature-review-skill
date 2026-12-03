# 模板安全适配子集与核验

## 支持范围

`pptx_build.py --template` 仅接受同时满足下列条件的模板：

1. 恰好一个 slide master 和一个 theme；
2. 页面精确为 12192000×6858000 EMU（标准 16:9）；
3. 存在 `type=blank` 或其他不含 title/body 等内容占位符的非内容版式；
4. presentation/master/layout/notesMaster/theme 双向关系及内部依赖闭包完整；
5. 不含 VBA/macro，保留部件不含外部关系。

满足时以 `template-safe-subset` 模式构建：原样保留实际 master、layouts、notes master、theme、
媒体及依赖；每张生成页引用选定的模板 layout。角色色与 minor Latin/EA 字体仅在主题可读时适配。

## 明确不做的事情

- 不进行语义占位符映射或填充，不宣称 placeholder-faithful。
- 不用文本框排布冒充占位符级继承。
- 不多母版/多主题自动选择，不自动缩放到 4:3 或其他页面尺寸。
- 不忽略断链、宏、外部依赖或不安全版式。

超范围时返回具体 unsupported_*、exit 2、不生成 PPTX，result 只能 partial/failed 并写 limits。

## 交付前证据

build_report 与指纹记录 selected layout/master/theme、effective style、模板原始字节、保留部件 SHA-256、
媒体和 Content Types 合并、关系完整性及确定性 ZIP 检查。之后必须：

```bash
python3 scripts/tpl_inspect.py --deck /app/output/deck.pptx \
  --template /input/template.pptx --report /app/output/deck_map.json
python3 scripts/tpl_check.py --pptx /app/output/deck.pptx \
  --template /input/template.pptx --style styles/academic_light.json \
  --report /app/output/tpl_report.json --strict-layout
```

`inheritance_verified=true` 仅表示每页引用的版式来自模板，不表示占位符级填充。
