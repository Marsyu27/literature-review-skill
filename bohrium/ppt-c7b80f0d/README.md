# paper-to-deck-studio（参赛提交说明）

面向「论文转学术 PPT」的 Agent Skill：论文 → 主线骨架 → 页级主张与证据映射 → 模板内排版 →
可编辑 PPTX → 真实渲染预览的可复核链路。

- 入口与完整使用说明：**[SKILL.md](SKILL.md)**（调用步骤、目录约定、异常处理、自查方法）。
- 脚本（核心仅依赖 Python ≥3.8 标准库；LibreOffice 用于真实渲染预览；python-pptx 为可选增强）：
  - `scripts/ppt_ledger.py`：页级台账校验——页码级证据映射、要点纪律、备注与页面文字不重复、
    数字被 data_claims 覆盖、页数与时长匹配
  - `scripts/pptx_build.py`：**纯标准库 PPTX 构建器**（无 python-pptx 依赖）——角色色带标题栏、
    左文右图、页脚证据行、讲稿备注页；`--template` 模式保留模板母版/主题重打包
  - `scripts/deck_check.py`：包结构校验 + LibreOffice 真实转 PDF + pdftoppm 逐页预览 + 字体检查
- 主题预设：`styles/`（academic_light / academic_dark，含角色配色与字号层级）。
- 规范：`references/`（主线骨架、证据映射、schema、导出合规、result 契约）。
- 示例：`examples/minimal/`（**合成示例**，完整命令序列与产物形态，非正式案例结果）。

依赖与安装：无额外安装；将本目录整体置于 `/skills/weekly-skill/` 即可被 Agent 调用。
版本 1.0.0（2026-11）。
