# 模板套用与继承关系规范

## 继承链（tpl_inspect.py 可查）

```
theme（主题色板 + 主题字体）→ master（母版）→ layout（版式 + 占位符）→ slide（内容页）
```

1. **清点先行**：拿到模板先跑 tpl_inspect.py 出 template_map.json——母版/版式清单、
   每个版式的占位符（type/idx/几何）、主题色板与字体、页面尺寸。
   不许在不读模板结构的情况下"套模板"。
2. **版式选择**：内容页优先选用模板的 content/blank 版式；template_map 列出全部版式
   供选择，选择理由写 changes.json。
3. **占位符缺失的替代**：模板版式没有匹配占位符时，以文本框在版心内排布
   （遵循 layout-rules.md 的版心与对齐规则），并在 build_report 记录降级；
   不得把内容放到版心外或覆盖页脚区。
4. **继承验证**：产物跑 tpl_inspect.py --deck out.pptx --template 模板，
   `inheritance_verified=true` 才说明每页引用的版式确实来自模板。

## 主题自适应（pptx_build.py 模板模式自动执行）

1. 读取模板第一个 theme 部件的 clrScheme（dk1/lt1/dk2/lt2/accent1–6）与
   major/minor 字体（latin + ea）。
2. 角色色带映射：title→accent1、background→accent2、methods→accent3、results→accent4、
   discussion→accent5、conclusion→dk2、limitations/backup→accent6。
   **不引入模板外的新强调色**；off-theme 颜色由 tpl_check 列出。
3. 字体：中文 ea 字体继承模板 minorFont 的 ea 声明；拉丁字体继承 minorFont latin。
4. theme_adaptation 明细写入 build_report.json（映射了哪些槽位、继承了哪个字体）。

## 主题色符合性（tpl_check 核验）

- 页面上允许的颜色 = 模板主题色板 ∪ 中性色集（白/黑/灰阶）∪ style 预设声明的角色色。
- 其余颜色一律列为 off-theme 警告（常见于从别处复制页面带入的杂色）。

## 起始 deck（edit/adapt 任务）

- template 模式保留起始 deck 的母版、版式、主题与媒体，重建内容页；
  旧页面的处理方式（弃用/迁移到 backup）写入 changes.json。
