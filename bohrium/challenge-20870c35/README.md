# talk-content-studio（参赛提交说明）

面向「学术汇报内容组织」的 Agent Skill：报告目标 → 听众画像 → 叙事顺序 → 页级重点与证据强度 →
问答准备的组织闭环，最终交付可编辑 PPTX、讲稿备注与真实渲染预览。

- 入口与完整使用说明：**[SKILL.md](SKILL.md)**（调用步骤、目录约定、异常处理、自查方法）。
- 脚本（核心仅依赖 Python ≥3.8 标准库；LibreOffice 用于真实渲染；python-pptx 为可选增强）：
  - `scripts/talk_ledger.py`：**组织层校验**——可检查目标登记、听众类型与背景比例上限、
    叙事主骨架顺序、证据强度校准（strong 须数据/测量图支撑，preliminary 须写明局限）、
    问答四类覆盖与备用页存在性、页码证据、备注重叠、数字口径一致
  - `scripts/pptx_build.py`：纯标准库 PPTX 构建器；`--template` 保留模板母版/主题
  - `scripts/deck_check.py`：包结构校验 + LibreOffice 真实转 PDF + 逐页 PNG 预览 + 字体检查
- 主题预设：`styles/`（academic_light / academic_dark）。
- 规范：`references/`（内容组织规则、**听众画像与配比**、schema、导出合规、result 契约）。
- 示例：`examples/minimal/`（**合成示例**：评审听众 8 分钟版，含四类问答与备用页）。

依赖与安装：无额外安装；将本目录整体置于 `/skills/weekly-skill/` 即可被 Agent 调用。
版本 1.0.0（2026-11）。
